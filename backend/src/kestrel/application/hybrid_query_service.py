"""Hybrid semantic + lexical retrieval use case with non-PII telemetry."""

from __future__ import annotations

import math
import time
from typing import Any

from opentelemetry import trace
from pydantic import BaseModel

from kestrel.adapters.telemetry import MetricsBundle
from kestrel.domain.models import RetrievedCandidate
from kestrel.domain.ports import LLMPort, VectorStorePort


class SearchResult(BaseModel):
    """Ranked hybrid retrieval candidates with execution parameters and trace ID."""

    results: list[RetrievedCandidate]
    duration_ms: float
    ef_search: int
    alpha: float
    candidate_k: int
    trace_id: str | None = None


def _validate_alpha(alpha: float) -> float:
    if isinstance(alpha, bool) or not math.isfinite(alpha) or not (0.0 <= alpha <= 1.0):
        raise ValueError(f"alpha must be a finite float in [0.0, 1.0], got {alpha!r}.")
    return float(alpha)


def _validate_ef_search(ef_search: int) -> int:
    if isinstance(ef_search, bool) or not (1 <= ef_search <= 1000):
        raise ValueError(f"ef_search must be an integer in [1, 1000], got {ef_search!r}.")
    return ef_search


class HybridQueryService:
    """Executes query embedding, hybrid RRF search, metrics, and PII-safe tracing."""

    def __init__(
        self,
        llm: LLMPort,
        vector_store: VectorStorePort,
        metrics: MetricsBundle | None = None,
        tracer: trace.Tracer | None = None,
        default_ef_search: int = 100,
        default_alpha: float = 0.5,
    ) -> None:
        self._llm = llm
        self._vector_store = vector_store
        self._metrics = metrics
        self._tracer = tracer or trace.get_tracer("kestrel.application.hybrid_query")
        self._default_ef_search = _validate_ef_search(default_ef_search)
        self._default_alpha = _validate_alpha(default_alpha)

    async def search(
        self,
        query: str,
        *,
        top_k: int = 5,
        candidate_k: int | None = None,
        alpha: float | None = None,
        ef_search: int | None = None,
        metadata_filter: dict[str, Any] | None = None,
    ) -> SearchResult:
        """Run hybrid retrieval and record latency and safe non-PII span attributes."""
        if not query.strip():
            raise ValueError("Query must not be empty.")
        if isinstance(top_k, bool) or top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k!r}.")

        resolved_candidate_k = candidate_k if candidate_k is not None else max(top_k * 4, 20)
        if isinstance(resolved_candidate_k, bool) or resolved_candidate_k < top_k:
            raise ValueError(
                f"candidate_k ({resolved_candidate_k!r}) must be >= top_k ({top_k!r})."
            )
        resolved_alpha = (
            self._default_alpha if alpha is None else _validate_alpha(alpha)
        )
        resolved_ef_search = (
            self._default_ef_search if ef_search is None else _validate_ef_search(ef_search)
        )

        with self._tracer.start_as_current_span("kestrel.hybrid_search") as span:
            start = time.perf_counter()
            embeddings = await self._llm.embed([query])
            if len(embeddings) != 1:
                raise ValueError(
                    f"Embedding provider returned {len(embeddings)} vectors for 1 query."
                )

            candidates = await self._vector_store.hybrid_search(
                query,
                embeddings[0],
                top_k=top_k,
                candidate_k=resolved_candidate_k,
                alpha=resolved_alpha,
                ef_search=resolved_ef_search,
                metadata_filter=metadata_filter,
            )
            elapsed_seconds = time.perf_counter() - start
            duration_ms = elapsed_seconds * 1000.0

            if self._metrics is not None:
                self._metrics.retrieval_duration_seconds.observe(elapsed_seconds)

            # Record only aggregate, non-PII execution metadata on the span.
            span.set_attribute("top_k", top_k)
            span.set_attribute("candidate_k", resolved_candidate_k)
            span.set_attribute("alpha", resolved_alpha)
            span.set_attribute("ef_search", resolved_ef_search)
            span.set_attribute("has_filter", bool(metadata_filter))
            span.set_attribute("result_count", len(candidates))
            span.set_attribute("duration_ms", round(duration_ms, 3))

            span_context = span.get_span_context()
            trace_id = format(span_context.trace_id, "032x") if span_context.is_valid else None

        return SearchResult(
            results=candidates,
            duration_ms=duration_ms,
            ef_search=resolved_ef_search,
            alpha=resolved_alpha,
            candidate_k=resolved_candidate_k,
            trace_id=trace_id,
        )
