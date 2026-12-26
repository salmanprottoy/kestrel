"""Unit tests for the LangGraph corrective RAG AgentWorkflow."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kestrel.adapters.telemetry import create_metrics_bundle
from kestrel.application import (
    AgentRunResult,
    AgentStep,
    AgentWorkflow,
    HybridQueryService,
)
from kestrel.application.prompts import ABSTENTION_ANSWER
from kestrel.domain.models import (
    AbstentionReason,
    Chunk,
    Citation,
    Document,
    GroundedResponse,
    RetrievedCandidate,
)

_TRACE_ID_HEX_RE = re.compile(r"^[0-9a-f]{32}$")


def _make_candidate(
    chunk_id: int,
    content: str = "halfvec stores 16-bit floats.",
    *,
    rrf_score: float = 0.016,
    source_uri: str = "docs/pgvector.md",
) -> RetrievedCandidate:
    return RetrievedCandidate(
        chunk_id=chunk_id,
        document_id=uuid4(),
        content=content,
        metadata={"source_uri": source_uri},
        rrf_score=rrf_score,
    )


class FakeLLM:
    """Controllable LLMPort double for AgentWorkflow tests."""

    def __init__(
        self,
        *,
        reformulated_queries: list[str] | None = None,
        answer_text: str = "Grounded answer [chunk 1].",
        degraded: bool = False,
        citation_chunk_ids: list[int] | None = None,
        dim: int = 8,
    ) -> None:
        self._dim = dim
        self._reformulated_queries = list(reformulated_queries or [])
        self._answer_text = answer_text
        self._degraded = degraded
        self._citation_chunk_ids = citation_chunk_ids
        self.reformulate_calls: list[tuple[str, int]] = []
        self.generate_calls: list[tuple[str, list[int]]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.1] * self._dim for _ in texts]

    async def reformulate_query(self, query: str, attempt: int) -> str:
        self.reformulate_calls.append((query, attempt))
        if self._reformulated_queries:
            return self._reformulated_queries.pop(0)
        return f"{query} refined {attempt}"

    async def generate_grounded_answer(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
    ) -> GroundedResponse:
        self.generate_calls.append((query, [c.chunk_id for c in candidates]))
        if self._citation_chunk_ids is not None:
            citations = [
                Citation(
                    chunk_id=cid,
                    document_id=uuid4(),
                    excerpt="Referenced excerpt.",
                    rrf_score=0.5,
                )
                for cid in self._citation_chunk_ids
            ]
        else:
            citations = [
                Citation(
                    chunk_id=candidates[0].chunk_id,
                    document_id=candidates[0].document_id,
                    excerpt=candidates[0].content[:40],
                    rrf_score=candidates[0].rrf_score,
                )
            ]
        return GroundedResponse(
            answer=self._answer_text,
            grounded=True,
            citations=citations,
            degraded=self._degraded,
        )


class FakeVectorStore:
    """In-memory VectorStorePort returning scripted candidate lists per search call."""

    def __init__(self, responses: list[list[RetrievedCandidate]]) -> None:
        self._responses = list(responses)
        self.search_queries: list[str] = []
        self.search_filters: list[dict[str, Any] | None] = []

    async def get_document_by_uri(self, source_uri: str) -> Document | None:
        return None

    async def upsert_document(
        self,
        document: Document,
        chunks: Sequence[tuple[Chunk, Sequence[float]]],
    ) -> Document:
        return document

    async def delete_document(self, source_uri: str) -> bool:
        return False

    async def get_document_chunks(self, document_id: UUID) -> list[Chunk]:
        return []

    async def hybrid_search(
        self,
        query: str,
        embedding: Sequence[float],
        *,
        top_k: int = 20,
        candidate_k: int = 40,
        alpha: float = 0.5,
        ef_search: int = 100,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[RetrievedCandidate]:
        self.search_queries.append(query)
        self.search_filters.append(metadata_filter)
        if not self._responses:
            return []
        batch = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        return batch[:top_k]


class FakeReranker:
    """RerankerPort double recording invocations and applying a fixed score mapping."""

    def __init__(self, scores_by_id: dict[int, float]) -> None:
        self._scores_by_id = scores_by_id
        self.calls: list[tuple[str, list[int], int, float]] = []

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
        *,
        top_k: int = 5,
        score_threshold: float = -5.0,
    ) -> list[RetrievedCandidate]:
        self.calls.append((query, [c.chunk_id for c in candidates], top_k, score_threshold))
        scored = [
            c.model_copy(update={"rerank_score": self._scores_by_id.get(c.chunk_id, -10.0)})
            for c in candidates
            if self._scores_by_id.get(c.chunk_id, -10.0) > score_threshold
        ]
        scored.sort(key=lambda item: item.rerank_score or 0.0, reverse=True)
        return scored[:top_k]


def _make_tracer() -> tuple[TracerProvider, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


async def test_happy_path_grounded_answer_records_trace_and_metrics() -> None:
    c1 = _make_candidate(1, "halfvec uses 2 bytes per dimension.", rrf_score=0.018)
    c2 = _make_candidate(2, "HNSW indexes support halfvec_cosine_ops.", rrf_score=0.015)
    store = FakeVectorStore([[c1, c2]])
    llm = FakeLLM(answer_text="halfvec uses 2 bytes per dim [chunk 1].")
    provider, exporter = _make_tracer()
    tracer = provider.get_tracer("test.agent")
    metrics = create_metrics_bundle()
    query_service = HybridQueryService(llm=llm, vector_store=store, metrics=metrics, tracer=tracer)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, metrics=metrics, tracer=tracer)

    result = await workflow.run(
        "How many bytes does halfvec use?",
        metadata_filter={"doc_type": "markdown"},
        transport="mcp",
    )

    assert isinstance(result, AgentRunResult)
    assert result.response.grounded is True
    assert result.response.attempts == 1
    assert result.response.degraded is False
    assert result.response.abstention_reason is None
    assert len(result.response.citations) == 1
    assert result.response.citations[0].chunk_id == 1
    assert result.response.citations[0].document_id == c1.document_id
    assert result.response.citations[0].rrf_score == c1.rrf_score
    assert result.response.citations[0].source_uri == "docs/pgvector.md"
    assert result.trace_id is not None
    assert _TRACE_ID_HEX_RE.match(result.trace_id)
    assert result.response.trace_id == result.trace_id
    assert result.candidates_considered == 2
    assert [step.node for step in result.steps] == ["retrieve", "generate"]
    assert all(isinstance(step, AgentStep) for step in result.steps)
    assert llm.reformulate_calls == []
    assert store.search_filters == [{"doc_type": "markdown"}]

    exposition = metrics.exposition().decode("utf-8")
    assert 'kestrel_agent_runs_total{degraded="false",grounded="true",transport="mcp"} 1.0' in (
        exposition
    )
    assert "kestrel_agent_duration_seconds_count 1.0" in exposition

    span_names = [s.name for s in exporter.get_finished_spans()]
    assert "kestrel.agent.run" in span_names
    assert "kestrel.agent.retrieve" in span_names
    assert "kestrel.agent.generate" in span_names


async def test_bounded_retry_reformulates_once_and_succeeds() -> None:
    weak = _make_candidate(1, "vague match", rrf_score=0.002)
    strong_1 = _make_candidate(10, "exact match 1", rrf_score=0.019)
    strong_2 = _make_candidate(11, "exact match 2", rrf_score=0.015)
    store = FakeVectorStore([[weak], [strong_1, strong_2]])
    llm = FakeLLM(reformulated_queries=["pgvector halfvec memory savings"])
    provider, _ = _make_tracer()
    tracer = provider.get_tracer("test.agent")
    query_service = HybridQueryService(llm=llm, vector_store=store, tracer=tracer)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, tracer=tracer, max_attempts=2)

    result = await workflow.run("hv ram?")

    assert result.response.grounded is True
    assert result.response.attempts == 2
    assert [step.node for step in result.steps] == [
        "retrieve",
        "reformulate",
        "retrieve",
        "generate",
    ]
    assert llm.reformulate_calls == [("hv ram?", 2)]
    assert store.search_queries == ["hv ram?", "pgvector halfvec memory savings"]
    assert llm.generate_calls[0][0] == "hv ram?"
    assert llm.generate_calls[0][1] == [10, 11]
    assert result.candidates_considered == 3


async def test_empty_reformulation_retains_active_query() -> None:
    weak = _make_candidate(1, "weak match", rrf_score=0.001)
    store = FakeVectorStore([[weak], [weak]])
    llm = FakeLLM(reformulated_queries=["   "])
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, max_attempts=2)

    result = await workflow.run("original query")

    assert result.response.grounded is False
    assert result.response.attempts == 2
    assert result.response.abstention_reason == AbstentionReason.BELOW_CONFIDENCE_FLOOR
    assert store.search_queries == ["original query", "original query"]
    reform_step = next(step for step in result.steps if step.node == "reformulate")
    assert reform_step.detail == "empty_reformulation_retained"


async def test_unanswerable_no_candidates_abstains_after_max_attempts() -> None:
    store = FakeVectorStore([[], []])
    llm = FakeLLM(reformulated_queries=["retry query"])
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, max_attempts=2)

    result = await workflow.run("totally off-corpus topic")

    assert result.response.grounded is False
    assert result.response.citations == []
    assert result.response.abstention_reason == AbstentionReason.NO_CANDIDATES
    assert result.response.answer == ABSTENTION_ANSWER
    assert result.response.attempts == 2
    assert len(llm.reformulate_calls) == 1
    assert len(store.search_queries) == 2
    assert llm.generate_calls == []
    assert [step.node for step in result.steps] == [
        "retrieve",
        "reformulate",
        "retrieve",
        "abstain",
    ]


async def test_low_rrf_abstains_with_below_confidence_floor() -> None:
    low_1 = _make_candidate(1, "weak 1", rrf_score=0.003)
    low_2 = _make_candidate(2, "weak 2", rrf_score=0.004)
    store = FakeVectorStore([[low_1, low_2], [low_1, low_2]])
    llm = FakeLLM(reformulated_queries=["retry low rrf"])
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(
        query_service=query_service,
        llm=llm,
        max_attempts=2,
        min_candidates=2,
        min_mean_rrf=0.008,
    )

    result = await workflow.run("ambiguous low rrf query")

    assert result.response.grounded is False
    assert result.response.abstention_reason == AbstentionReason.BELOW_CONFIDENCE_FLOOR
    assert result.response.attempts == 2
    assert llm.generate_calls == []


async def test_reranker_skipped_when_disabled_even_if_provided() -> None:
    c1 = _make_candidate(1, "chunk 1", rrf_score=0.02)
    c2 = _make_candidate(2, "chunk 2", rrf_score=0.015)
    store = FakeVectorStore([[c1, c2]])
    llm = FakeLLM()
    reranker = FakeReranker({1: 2.0, 2: 1.0})
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(
        query_service=query_service,
        llm=llm,
        reranker=reranker,
        enable_reranker=False,
    )

    result = await workflow.run("test query")

    assert result.response.grounded is True
    assert reranker.calls == []
    assert "rerank" not in [step.node for step in result.steps]


async def test_reranker_enabled_filters_and_orders_candidates() -> None:
    c1 = _make_candidate(1, "chunk 1", rrf_score=0.02)
    c2 = _make_candidate(2, "chunk 2", rrf_score=0.015)
    c3 = _make_candidate(3, "chunk 3", rrf_score=0.012)
    store = FakeVectorStore([[c1, c2, c3]])
    llm = FakeLLM()
    reranker = FakeReranker({1: -8.0, 2: 1.2, 3: 3.4})
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(
        query_service=query_service,
        llm=llm,
        reranker=reranker,
        enable_reranker=True,
        rerank_top_k=2,
        rerank_score_threshold=-5.0,
    )

    result = await workflow.run("test query")

    assert result.response.grounded is True
    assert len(reranker.calls) == 1
    assert [step.node for step in result.steps] == ["retrieve", "rerank", "generate"]
    assert llm.generate_calls[0][1] == [3, 2]
    assert result.response.citations[0].chunk_id == 3


async def test_reranker_dropping_all_candidates_triggers_abstention() -> None:
    c1 = _make_candidate(1, "chunk 1", rrf_score=0.02)
    c2 = _make_candidate(2, "chunk 2", rrf_score=0.015)
    store = FakeVectorStore([[c1, c2]])
    llm = FakeLLM()
    reranker = FakeReranker({1: -9.0, 2: -7.5})
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(
        query_service=query_service,
        llm=llm,
        reranker=reranker,
        enable_reranker=True,
        rerank_score_threshold=-5.0,
    )

    result = await workflow.run("test query")

    assert result.response.grounded is False
    assert result.response.abstention_reason == AbstentionReason.NO_CANDIDATES
    assert llm.generate_calls == []
    assert [step.node for step in result.steps] == ["retrieve", "rerank", "abstain"]


async def test_degraded_llm_fallback_preserved_with_bound_citations() -> None:
    c1 = _make_candidate(5, "Relevant excerpt from pgvector docs.", rrf_score=0.02)
    c2 = _make_candidate(6, "Second excerpt.", rrf_score=0.015)
    store = FakeVectorStore([[c1, c2]])
    llm = FakeLLM(
        answer_text="Degraded excerpt fallback [chunk 5].",
        degraded=True,
    )
    metrics = create_metrics_bundle()
    query_service = HybridQueryService(llm=llm, vector_store=store, metrics=metrics)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, metrics=metrics)

    result = await workflow.run("question")

    assert result.response.grounded is True
    assert result.response.degraded is True
    assert result.response.citations[0].chunk_id == 5
    assert result.response.citations[0].document_id == c1.document_id
    exposition = metrics.exposition().decode("utf-8")
    assert 'kestrel_agent_runs_total{degraded="true",grounded="true",transport="http"} 1.0' in (
        exposition
    )


async def test_hallucinated_citations_converted_to_structured_abstention() -> None:
    c1 = _make_candidate(1, "Real chunk 1.", rrf_score=0.02)
    c2 = _make_candidate(2, "Real chunk 2.", rrf_score=0.016)
    store = FakeVectorStore([[c1, c2]])
    llm = FakeLLM(
        answer_text="Made up [chunk 999].",
        citation_chunk_ids=[999],
    )
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(query_service=query_service, llm=llm)

    result = await workflow.run("question")

    assert result.response.grounded is False
    assert result.response.citations == []
    assert result.response.abstention_reason == AbstentionReason.INSUFFICIENT_EVIDENCE
    assert result.response.answer == ABSTENTION_ANSWER
    assert result.response.attempts == 1


async def test_stream_events_emits_step_answer_done_in_order() -> None:
    c1 = _make_candidate(1, "Chunk one.", rrf_score=0.02)
    c2 = _make_candidate(2, "Chunk two.", rrf_score=0.018)
    store = FakeVectorStore([[c1, c2]])
    llm = FakeLLM(answer_text="Streamed answer [chunk 1].")
    provider, _ = _make_tracer()
    tracer = provider.get_tracer("test.agent")
    metrics = create_metrics_bundle()
    query_service = HybridQueryService(llm=llm, vector_store=store, metrics=metrics, tracer=tracer)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, metrics=metrics, tracer=tracer)

    events: list[tuple[str, dict[str, Any]]] = []
    async for event_name, payload in workflow.stream_events("streamed question"):
        events.append((event_name, payload))

    event_names = [name for name, _ in events]
    assert event_names == ["step", "step", "answer", "done"]
    assert events[0][1]["node"] == "retrieve"
    assert events[1][1]["node"] == "generate"
    assert events[2][1]["grounded"] is True
    assert events[2][1]["answer"] == "Streamed answer [chunk 1]."
    assert _TRACE_ID_HEX_RE.match(events[3][1]["trace_id"])
    assert events[3][1]["attempts"] == 1
    assert events[3][1]["grounded"] is True
    assert events[3][1]["candidates_considered"] == 2
    assert events[3][1]["duration_ms"] >= 0.0

    exposition = metrics.exposition().decode("utf-8")
    assert 'kestrel_agent_runs_total{degraded="false",grounded="true",transport="sse"} 1.0' in (
        exposition
    )


async def test_otel_spans_exclude_all_canary_pii_strings() -> None:
    canary_question = "CANARY_SECRET_QUESTION_7f9a2b"
    canary_reformulated = "CANARY_REFORMULATED_QUERY_9e1c4d"
    canary_chunk = "CANARY_DOCUMENT_BODY_3b8d5e"
    canary_answer = "CANARY_GENERATED_ANSWER_6a0f2c"
    canary_filter_value = "CANARY_FILTER_TENANT_1d4e7f"

    weak = _make_candidate(1, canary_chunk, rrf_score=0.002)
    strong_1 = _make_candidate(10, canary_chunk, rrf_score=0.02)
    strong_2 = _make_candidate(11, f"{canary_chunk} second", rrf_score=0.018)
    store = FakeVectorStore([[weak], [strong_1, strong_2]])
    llm = FakeLLM(
        reformulated_queries=[canary_reformulated],
        answer_text=f"{canary_answer} [chunk 10]",
    )
    provider, exporter = _make_tracer()
    tracer = provider.get_tracer("test.agent.pii")
    query_service = HybridQueryService(llm=llm, vector_store=store, tracer=tracer)
    workflow = AgentWorkflow(query_service=query_service, llm=llm, tracer=tracer, max_attempts=2)

    result = await workflow.run(
        canary_question,
        metadata_filter={"tenant": canary_filter_value},
    )
    assert result.response.grounded is True

    spans = exporter.get_finished_spans()
    span_names = {s.name for s in spans}
    assert {
        "kestrel.agent.run",
        "kestrel.agent.retrieve",
        "kestrel.agent.reformulate",
        "kestrel.agent.generate",
    }.issubset(span_names)

    canaries = (
        canary_question,
        canary_reformulated,
        canary_chunk,
        canary_answer,
        canary_filter_value,
    )
    for span in spans:
        serialized = repr(dict(span.attributes or {})) + repr(span.events) + span.name
        for canary in canaries:
            assert canary not in serialized, f"Canary {canary!r} leaked in span {span.name}"

    for step in result.steps:
        serialized_step = step.model_dump_json()
        for canary in canaries:
            assert canary not in serialized_step, f"Canary {canary!r} leaked in step {step.node}"


@pytest.mark.parametrize("bad_question", ["", "   ", "\n\t"])
async def test_empty_question_raises_value_error(bad_question: str) -> None:
    store = FakeVectorStore([])
    llm = FakeLLM()
    query_service = HybridQueryService(llm=llm, vector_store=store)
    workflow = AgentWorkflow(query_service=query_service, llm=llm)

    with pytest.raises(ValueError, match="Question must not be empty"):
        await workflow.run(bad_question)

    with pytest.raises(ValueError, match="Question must not be empty"):
        async for _ in workflow.stream_events(bad_question):
            pass


def test_constructor_validates_bounds() -> None:
    store = FakeVectorStore([])
    llm = FakeLLM()
    query_service = HybridQueryService(llm=llm, vector_store=store)

    with pytest.raises(ValueError, match="max_attempts"):
        AgentWorkflow(query_service=query_service, llm=llm, max_attempts=0)
    with pytest.raises(ValueError, match="min_candidates"):
        AgentWorkflow(query_service=query_service, llm=llm, min_candidates=0)
    with pytest.raises(ValueError, match="min_mean_rrf"):
        AgentWorkflow(query_service=query_service, llm=llm, min_mean_rrf=-0.1)
    with pytest.raises(ValueError, match="rerank_top_k"):
        AgentWorkflow(query_service=query_service, llm=llm, rerank_top_k=0)
    with pytest.raises(ValueError, match="retrieval_top_k"):
        AgentWorkflow(query_service=query_service, llm=llm, retrieval_top_k=0)
