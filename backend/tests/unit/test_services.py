"""Unit tests for IngestService and HybridQueryService using fake ports."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from prometheus_client import generate_latest

from kestrel.adapters.chunker import ChunkerConfig, StructuralChunker, compute_content_hash
from kestrel.adapters.telemetry import create_metrics_bundle
from kestrel.application import HybridQueryService, IngestService
from kestrel.domain.models import (
    AbstentionReason,
    Chunk,
    DocType,
    Document,
    GroundedResponse,
    RetrievedCandidate,
)


class FakeLLM:
    """In-memory LLMPort double tracking embedding batch calls."""

    def __init__(self, dim: int = 8) -> None:
        self._dim = dim
        self.embed_batches: list[list[str]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        batch = list(texts)
        self.embed_batches.append(batch)
        return [[float(idx + 1)] + [0.0] * (self._dim - 1) for idx in range(len(batch))]

    async def reformulate_query(self, query: str, attempt: int) -> str:
        return f"{query} {attempt}"

    async def generate_grounded_answer(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
    ) -> GroundedResponse:
        return GroundedResponse(
            answer="Insufficient evidence.",
            grounded=False,
            abstention_reason=AbstentionReason.NO_CANDIDATES,
        )


class FakeVectorStore:
    """In-memory VectorStorePort double tracking persistence and search calls."""

    def __init__(self) -> None:
        self.docs_by_uri: dict[str, Document] = {}
        self.chunks_by_doc: dict[UUID, list[tuple[Chunk, list[float]]]] = {}
        self.upsert_calls = 0
        self.search_calls: list[dict[str, Any]] = []
        self.canned_results: list[RetrievedCandidate] = []

    async def get_document_by_uri(self, source_uri: str) -> Document | None:
        return self.docs_by_uri.get(source_uri)

    async def upsert_document(
        self,
        document: Document,
        chunks: Sequence[tuple[Chunk, Sequence[float]]],
    ) -> Document:
        self.upsert_calls += 1
        existing = self.docs_by_uri.get(document.source_uri)
        canonical = (
            document.model_copy(update={"id": existing.id})
            if existing is not None
            else document
        )
        self.docs_by_uri[canonical.source_uri] = canonical
        self.chunks_by_doc[canonical.id] = [(c, list(vec)) for c, vec in chunks]
        return canonical

    async def delete_document(self, source_uri: str) -> bool:
        doc = self.docs_by_uri.pop(source_uri, None)
        if doc is None:
            return False
        self.chunks_by_doc.pop(doc.id, None)
        return True

    async def get_document_chunks(self, document_id: UUID) -> list[Chunk]:
        return [c for c, _ in self.chunks_by_doc.get(document_id, [])]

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
        self.search_calls.append(
            {
                "query": query,
                "embedding": list(embedding),
                "top_k": top_k,
                "candidate_k": candidate_k,
                "alpha": alpha,
                "ef_search": ef_search,
                "metadata_filter": metadata_filter,
            }
        )
        return self.canned_results[:top_k]


async def test_ingest_batches_skips_unchanged_and_reingests_changed() -> None:
    chunker = StructuralChunker(ChunkerConfig(chunk_size_tokens=200, chunk_overlap_tokens=0))
    llm = FakeLLM(dim=4)
    store = FakeVectorStore()
    service = IngestService(chunker=chunker, llm=llm, vector_store=store, batch_size=2)

    content_v1 = (
        "# Architecture\n\n"
        "## Storage\n\nPostgreSQL stores vectors as halfvec(1536).\n\n"
        "## Indexing\n\nHNSW speeds approximate nearest neighbor search.\n\n"
        "## Lexical\n\nGIN indexes power full-text search over tsvector columns.\n\n"
        "## Fusion\n\nReciprocal Rank Fusion blends semantic and lexical rankings.\n\n"
        "## Telemetry\n\nOpenTelemetry exports aggregate spans without raw prompts.\n"
    )
    res1 = await service.ingest_document(
        source_uri="docs://arch.md",
        title="Architecture",
        content=content_v1,
        doc_type=DocType.MARKDOWN,
        metadata={"category": "core"},
    )
    assert res1.skipped is False
    assert res1.chunk_count == 5
    assert store.upsert_calls == 1
    assert [len(b) for b in llm.embed_batches] == [2, 2, 1]

    persisted = store.docs_by_uri["docs://arch.md"]
    assert persisted.content_hash == compute_content_hash(content_v1, DocType.MARKDOWN)
    assert persisted.id == res1.document_id

    # Repeat unchanged content -> skips embedding and upsert.
    llm.embed_batches.clear()
    res_skip = await service.ingest_document(
        source_uri="docs://arch.md",
        title="Architecture",
        content=content_v1,
        doc_type=DocType.MARKDOWN,
        metadata={"category": "core"},
    )
    assert res_skip.skipped is True
    assert res_skip.chunk_count == 0
    assert res_skip.document_id == res1.document_id
    assert llm.embed_batches == []
    assert store.upsert_calls == 1

    # Updated content -> re-embeds and preserves canonical document ID.
    content_v2 = "# Architecture\n\n## Updated\n\nUpdated architecture specification.\n"
    res2 = await service.ingest_document(
        source_uri="docs://arch.md",
        title="Architecture v2",
        content=content_v2,
        doc_type=DocType.MARKDOWN,
        metadata={"category": "core"},
    )
    assert res2.skipped is False
    assert res2.chunk_count == 1
    assert res2.document_id == res1.document_id
    assert store.upsert_calls == 2
    assert [len(b) for b in llm.embed_batches] == [1]


async def test_ingest_rejects_empty_or_whitespace_content() -> None:
    service = IngestService(
        chunker=StructuralChunker(),
        llm=FakeLLM(),
        vector_store=FakeVectorStore(),
    )
    with pytest.raises(ValueError, match="no non-empty chunks"):
        await service.ingest_document(
            source_uri="docs://empty.md",
            title="Empty",
            content="   \n\t  ",
        )


async def test_ingest_rejects_invalid_batch_size() -> None:
    with pytest.raises(ValueError, match="batch_size"):
        IngestService(
            chunker=StructuralChunker(),
            llm=FakeLLM(),
            vector_store=FakeVectorStore(),
            batch_size=0,
        )


async def test_hybrid_query_emits_safe_span_and_records_metrics() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test.hybrid_query")

    metrics = create_metrics_bundle()
    llm = FakeLLM(dim=4)
    store = FakeVectorStore()
    doc_id = uuid4()
    secret_chunk_text = "CONFIDENTIAL_CHUNK_BODY_DO_NOT_EXPORT"
    store.canned_results = [
        RetrievedCandidate(
            chunk_id=7,
            document_id=doc_id,
            content=secret_chunk_text,
            metadata={"category": "pgvector"},
            rrf_score=0.031,
            semantic_score=0.91,
            lexical_score=0.45,
        )
    ]

    service = HybridQueryService(
        llm=llm,
        vector_store=store,
        metrics=metrics,
        tracer=tracer,
        default_ef_search=120,
        default_alpha=0.6,
    )
    sensitive_query = "SECRET_USER_QUERY_SSN_12345"
    sensitive_filter = {"tenant": "SECRET_TENANT_999"}

    result = await service.search(
        sensitive_query,
        top_k=3,
        metadata_filter=sensitive_filter,
    )

    assert len(result.results) == 1
    assert result.ef_search == 120
    assert result.alpha == 0.6
    assert result.candidate_k == 20
    assert result.duration_ms >= 0.0
    assert result.trace_id is not None and len(result.trace_id) == 32

    assert llm.embed_batches == [[sensitive_query]]
    assert len(store.search_calls) == 1
    assert store.search_calls[0]["metadata_filter"] == sensitive_filter
    assert store.search_calls[0]["candidate_k"] == 20

    # Prometheus histogram recorded exactly one observation.
    exposition = generate_latest(metrics.registry).decode("utf-8")
    assert "kestrel_retrieval_duration_seconds_count 1.0" in exposition

    # OTel span contains ONLY safe non-PII attributes.
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    assert span.name == "kestrel.hybrid_search"
    attrs = dict(span.attributes or {})
    assert set(attrs.keys()) == {
        "top_k",
        "candidate_k",
        "alpha",
        "ef_search",
        "has_filter",
        "result_count",
        "duration_ms",
    }
    assert attrs["top_k"] == 3
    assert attrs["candidate_k"] == 20
    assert attrs["alpha"] == 0.6
    assert attrs["ef_search"] == 120
    assert attrs["has_filter"] is True
    assert attrs["result_count"] == 1
    serialized_attrs = repr(attrs)
    assert sensitive_query not in serialized_attrs
    assert "SECRET_TENANT_999" not in serialized_attrs
    assert secret_chunk_text not in serialized_attrs


async def test_hybrid_query_rejects_empty_query() -> None:
    service = HybridQueryService(llm=FakeLLM(), vector_store=FakeVectorStore())
    with pytest.raises(ValueError, match="empty"):
        await service.search("   ")
