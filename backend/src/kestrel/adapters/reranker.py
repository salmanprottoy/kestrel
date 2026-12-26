"""Optional cross-encoder reranking adapters gated by ADR-003 ablation policy."""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable, Sequence
from typing import Any

from kestrel.config import Settings
from kestrel.domain.models import RetrievedCandidate
from kestrel.domain.ports import RerankerPort

ScoreFn = Callable[[str, Sequence[str]], Sequence[float]]


class NoOpReranker:
    """Default pass-through reranker used when ENABLE_RERANKER=false."""

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
        *,
        top_k: int = 5,
        score_threshold: float = -5.0,
    ) -> list[RetrievedCandidate]:
        """Return up to top_k candidates unchanged."""
        del query, score_threshold
        if top_k < 1:
            raise ValueError("top_k must be >= 1.")
        return list(candidates[:top_k])


class CrossEncoderReranker:
    """Cross-encoder reranker with lazy model loading and threshold filtering."""

    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        scorer: ScoreFn | None = None,
    ) -> None:
        self._model_name = model_name
        self._scorer = scorer
        self._model: Any = None

    def _load_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            module = importlib.import_module("sentence_transformers")
            cross_encoder_cls = module.CrossEncoder
        except (ImportError, AttributeError) as exc:
            raise RuntimeError(
                "CrossEncoderReranker requires the optional 'sentence-transformers' package. "
                "Install it before setting ENABLE_RERANKER=true, or provide a custom scorer."
            ) from exc
        self._model = cross_encoder_cls(self._model_name)
        return self._model

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
        *,
        top_k: int = 5,
        score_threshold: float = -5.0,
    ) -> list[RetrievedCandidate]:
        """Score candidates against query, filter by threshold, and return top_k."""
        if top_k < 1:
            raise ValueError("top_k must be >= 1.")
        if not candidates:
            return []

        texts = [candidate.content for candidate in candidates]
        if self._scorer is not None:
            raw_scores = self._scorer(query, texts)
        else:
            model = self._load_model()
            pairs = [(query, text) for text in texts]
            raw_scores = await asyncio.to_thread(model.predict, pairs)

        scores = [float(score) for score in raw_scores]
        if len(scores) != len(candidates):
            raise ValueError(
                f"Reranker returned {len(scores)} scores for {len(candidates)} candidates."
            )

        scored: list[RetrievedCandidate] = [
            candidate.model_copy(update={"rerank_score": score})
            for candidate, score in zip(candidates, scores, strict=True)
            if score > score_threshold
        ]
        scored.sort(
            key=lambda item: item.rerank_score if item.rerank_score is not None else 0.0,
            reverse=True,
        )
        return scored[:top_k]


def build_reranker(settings: Settings) -> RerankerPort:
    """Construct the configured reranker adapter honoring ENABLE_RERANKER."""
    if not settings.enable_reranker:
        return NoOpReranker()
    return CrossEncoderReranker(model_name=settings.reranker_model)
