"""Unit tests for reranker adapters and reranker/agent settings defaults."""

from __future__ import annotations

import sys
import types
from collections.abc import Sequence
from uuid import uuid4

import pytest

from kestrel.adapters.reranker import CrossEncoderReranker, NoOpReranker, build_reranker
from kestrel.config import Settings
from kestrel.domain.models import RetrievedCandidate
from kestrel.domain.ports import RerankerPort


def _make_candidate(
    chunk_id: int,
    content: str,
    *,
    rrf_score: float = 0.015,
    source_uri: str | None = None,
) -> RetrievedCandidate:
    metadata = {"source_uri": source_uri} if source_uri is not None else {}
    return RetrievedCandidate(
        chunk_id=chunk_id,
        document_id=uuid4(),
        content=content,
        metadata=metadata,
        rrf_score=rrf_score,
    )


def test_rerankers_satisfy_port_protocol() -> None:
    assert isinstance(NoOpReranker(), RerankerPort)
    assert isinstance(CrossEncoderReranker(), RerankerPort)


def test_settings_agent_and_reranker_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "ENABLE_RERANKER",
        "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
        "OTEL_CAPTURE_MESSAGE_CONTENT",
        "AGENT_MAX_ATTEMPTS",
        "AGENT_MIN_CANDIDATES",
        "AGENT_MIN_MEAN_RRF",
        "AGENT_RERANK_TOP_K",
        "AGENT_RERANK_SCORE_THRESHOLD",
        "RERANKER_MODEL",
        "FASTMCP_TELEMETRY_MODE",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(_env_file=None)
    assert settings.enable_reranker is False
    assert settings.otel_capture_message_content is False
    assert settings.agent_max_attempts == 2
    assert settings.agent_min_candidates == 2
    assert settings.agent_min_mean_rrf == pytest.approx(0.008)
    assert settings.agent_rerank_top_k == 5
    assert settings.agent_rerank_score_threshold == pytest.approx(-5.0)
    assert settings.reranker_model == "cross-encoder/ms-marco-MiniLM-L-6-v2"
    assert settings.fastmcp_telemetry_mode == "native"


def test_settings_env_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("AGENT_MIN_CANDIDATES", "4")
    monkeypatch.setenv("AGENT_MIN_MEAN_RRF", "0.012")
    monkeypatch.setenv("AGENT_RERANK_TOP_K", "7")
    monkeypatch.setenv("AGENT_RERANK_SCORE_THRESHOLD", "-2.5")
    monkeypatch.setenv("RERANKER_MODEL", "cross-encoder/custom-model")
    monkeypatch.setenv("FASTMCP_TELEMETRY_MODE", "off")

    settings = Settings(_env_file=None)
    assert settings.agent_max_attempts == 3
    assert settings.agent_min_candidates == 4
    assert settings.agent_min_mean_rrf == pytest.approx(0.012)
    assert settings.agent_rerank_top_k == 7
    assert settings.agent_rerank_score_threshold == pytest.approx(-2.5)
    assert settings.reranker_model == "cross-encoder/custom-model"
    assert settings.fastmcp_telemetry_mode == "off"


async def test_noop_reranker_returns_top_k_unchanged() -> None:
    candidates = [_make_candidate(i, f"chunk {i}") for i in range(1, 5)]
    reranker = NoOpReranker()

    result = await reranker.rerank("query", candidates, top_k=2, score_threshold=999.0)
    assert result == candidates[:2]
    assert all(c.rerank_score is None for c in result)


async def test_noop_reranker_rejects_invalid_top_k() -> None:
    with pytest.raises(ValueError, match="top_k"):
        await NoOpReranker().rerank("query", [], top_k=0)


async def test_cross_encoder_filters_threshold_sorts_desc_and_caps_top_k() -> None:
    candidates = [
        _make_candidate(1, "irrelevant"),
        _make_candidate(2, "exact threshold"),
        _make_candidate(3, "good match"),
        _make_candidate(4, "best match"),
        _make_candidate(5, "solid match"),
    ]
    scores_by_text = {
        "irrelevant": -8.0,
        "exact threshold": -5.0,
        "good match": 0.5,
        "best match": 4.2,
        "solid match": 1.8,
    }

    def fake_scorer(query: str, texts: Sequence[str]) -> Sequence[float]:
        assert query == "pgvector halfvec"
        return [scores_by_text[text] for text in texts]

    reranker = CrossEncoderReranker(scorer=fake_scorer)
    result = await reranker.rerank(
        "pgvector halfvec",
        candidates,
        top_k=2,
        score_threshold=-5.0,
    )

    assert [c.chunk_id for c in result] == [4, 5]
    assert [c.rerank_score for c in result] == [pytest.approx(4.2), pytest.approx(1.8)]
    # Original input candidates must remain unmodified.
    assert all(c.rerank_score is None for c in candidates)


async def test_cross_encoder_excludes_all_below_or_equal_threshold() -> None:
    candidates = [_make_candidate(1, "a"), _make_candidate(2, "b")]
    reranker = CrossEncoderReranker(scorer=lambda _q, _t: [-5.0, -5.1])

    result = await reranker.rerank("q", candidates, top_k=5, score_threshold=-5.0)
    assert result == []


async def test_cross_encoder_empty_candidates_skips_scorer_and_model_load() -> None:
    called = False

    def fail_scorer(_q: str, _t: Sequence[str]) -> Sequence[float]:
        nonlocal called
        called = True
        return []

    assert await CrossEncoderReranker(scorer=fail_scorer).rerank("q", []) == []
    assert not called
    # Without scorer and without sentence-transformers installed, empty input returns [].
    assert await CrossEncoderReranker().rerank("q", []) == []


async def test_cross_encoder_score_length_mismatch_raises() -> None:
    candidates = [_make_candidate(1, "a"), _make_candidate(2, "b")]
    reranker = CrossEncoderReranker(scorer=lambda _q, _t: [1.0])

    with pytest.raises(ValueError, match="1 scores for 2 candidates"):
        await reranker.rerank("q", candidates)


async def test_cross_encoder_invalid_top_k_raises() -> None:
    with pytest.raises(ValueError, match="top_k"):
        await CrossEncoderReranker(scorer=lambda _q, _t: []).rerank("q", [], top_k=0)


async def test_cross_encoder_missing_dependency_raises_clear_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    reranker = CrossEncoderReranker()

    with pytest.raises(RuntimeError, match="sentence-transformers"):
        await reranker.rerank("q", [_make_candidate(1, "hello")])


async def test_cross_encoder_lazily_loads_model_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load_count = 0

    class FakeCrossEncoder:
        def __init__(self, model_name: str) -> None:
            nonlocal load_count
            load_count += 1
            self.model_name = model_name

        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [float(idx + 1) for idx, _pair in enumerate(pairs)]

    fake_module = types.SimpleNamespace(CrossEncoder=FakeCrossEncoder)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)

    reranker = CrossEncoderReranker(model_name="cross-encoder/test-model")
    assert load_count == 0

    candidates = [_make_candidate(1, "first"), _make_candidate(2, "second")]
    first = await reranker.rerank("query", candidates, top_k=2)
    second = await reranker.rerank("query", candidates, top_k=2)

    assert load_count == 1
    assert [c.chunk_id for c in first] == [2, 1]
    assert [c.chunk_id for c in second] == [2, 1]


def test_build_reranker_respects_enable_reranker_flag() -> None:
    disabled = Settings(_env_file=None, enable_reranker=False)
    assert isinstance(build_reranker(disabled), NoOpReranker)

    enabled = Settings(
        _env_file=None,
        enable_reranker=True,
        reranker_model="cross-encoder/custom",
    )
    reranker = build_reranker(enabled)
    assert isinstance(reranker, CrossEncoderReranker)
    assert reranker._model_name == "cross-encoder/custom"
