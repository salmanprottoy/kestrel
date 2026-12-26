"""Integration tests for PostgresHybridAdapter against live PostgreSQL 17 + pgvector."""

from __future__ import annotations

import os
from uuid import uuid4

import asyncpg
import pytest

from kestrel.adapters.postgres_hybrid import (
    DEFAULT_EMBEDDING_DIM,
    PostgresHybridAdapter,
    compute_rrf_score,
)
from kestrel.domain.models import Chunk, DocType, Document

DEFAULT_DATABASE_URL = "postgresql://kestrel:kestrel@localhost:5432/kestrel"


def _asyncpg_dsn() -> str:
    url = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return url


def _basis_embedding(
    axis: int,
    secondary_axis: int | None = None,
    weight: float = 0.2,
) -> list[float]:
    vec = [0.0] * DEFAULT_EMBEDDING_DIM
    vec[axis] = 1.0
    if secondary_axis is not None:
        vec[secondary_axis] = weight
    return vec


async def test_document_upsert_update_and_cascade_delete() -> None:
    run_id = uuid4().hex
    uri = f"test://m1-hybrid/{run_id}/lifecycle.md"
    pool = await asyncpg.create_pool(_asyncpg_dsn(), min_size=1, max_size=2)
    adapter = PostgresHybridAdapter(pool)
    try:
        doc = Document(
            source_uri=uri,
            title="Lifecycle Test v1",
            doc_type=DocType.MARKDOWN,
            content_hash="sha256:v1",
            metadata={"run_id": run_id, "version": 1},
        )
        chunks_v1 = [
            (
                Chunk(
                    document_id=doc.id,
                    chunk_index=0,
                    content="Initial chunk zero about PostgreSQL storage.",
                    token_count=7,
                    metadata={"run_id": run_id, "h1": "Storage"},
                ),
                _basis_embedding(0),
            ),
            (
                Chunk(
                    document_id=doc.id,
                    chunk_index=1,
                    content="Initial chunk one about HNSW indexing.",
                    token_count=7,
                    metadata={"run_id": run_id, "h1": "Indexing"},
                ),
                _basis_embedding(1),
            ),
        ]

        persisted_v1 = await adapter.upsert_document(doc, chunks_v1)
        assert persisted_v1.source_uri == uri
        assert persisted_v1.title == "Lifecycle Test v1"
        assert persisted_v1.metadata == {"run_id": run_id, "version": 1}

        fetched = await adapter.get_document_by_uri(uri)
        assert fetched is not None
        assert fetched.id == persisted_v1.id
        assert fetched.content_hash == "sha256:v1"

        stored_v1 = await adapter.get_document_chunks(persisted_v1.id)
        assert [c.chunk_index for c in stored_v1] == [0, 1]
        assert stored_v1[0].id is not None

        # Re-upsert with a different Document UUID to verify canonical ID preservation
        # and atomic chunk replacement.
        doc_v2 = Document(
            id=uuid4(),
            source_uri=uri,
            title="Lifecycle Test v2",
            doc_type=DocType.MARKDOWN,
            content_hash="sha256:v2",
            metadata={"run_id": run_id, "version": 2},
        )
        chunks_v2 = [
            (
                Chunk(
                    document_id=doc_v2.id,
                    chunk_index=0,
                    content="Updated single chunk replacing previous chunks.",
                    token_count=7,
                    metadata={"run_id": run_id, "h1": "Updated"},
                ),
                _basis_embedding(2),
            ),
        ]
        persisted_v2 = await adapter.upsert_document(doc_v2, chunks_v2)
        assert persisted_v2.id == persisted_v1.id
        assert persisted_v2.title == "Lifecycle Test v2"
        assert persisted_v2.content_hash == "sha256:v2"

        stored_v2 = await adapter.get_document_chunks(persisted_v2.id)
        assert len(stored_v2) == 1
        assert stored_v2[0].content == "Updated single chunk replacing previous chunks."

        assert await adapter.delete_document(uri) is True
        assert await adapter.delete_document(uri) is False
        assert await adapter.get_document_by_uri(uri) is None
        assert await adapter.get_document_chunks(persisted_v2.id) == []
    finally:
        await adapter.delete_document(uri)
        await pool.close()


async def test_hybrid_rrf_ranking_filter_and_explain() -> None:
    run_id = uuid4().hex
    uri_a = f"test://m1-hybrid/{run_id}/doc-a.md"
    uri_b = f"test://m1-hybrid/{run_id}/doc-b.md"
    uri_c = f"test://m1-hybrid/{run_id}/doc-c.md"
    uri_d = f"test://m1-hybrid/{run_id}/doc-d.md"
    unique_token = f"kestrelrrf{run_id[:8]}"

    pool = await asyncpg.create_pool(_asyncpg_dsn(), min_size=1, max_size=2)
    adapter = PostgresHybridAdapter(pool)
    try:
        doc_a = Document(
            source_uri=uri_a,
            title="Semantic Leader",
            doc_type=DocType.MARKDOWN,
            content_hash="sha256:a",
            metadata={"run_id": run_id},
        )
        doc_b = Document(
            source_uri=uri_b,
            title="Lexical Leader",
            doc_type=DocType.MARKDOWN,
            content_hash="sha256:b",
            metadata={"run_id": run_id},
        )
        doc_c = Document(
            source_uri=uri_c,
            title="Balanced Fusion",
            doc_type=DocType.MARKDOWN,
            content_hash="sha256:c",
            metadata={"run_id": run_id},
        )
        doc_d = Document(
            source_uri=uri_d,
            title="Semantic Spacer",
            doc_type=DocType.MARKDOWN,
            content_hash="sha256:d",
            metadata={"run_id": run_id},
        )

        # doc_a: semantic rank 1 (axis 10), no lexical match
        await adapter.upsert_document(
            doc_a,
            [
                (
                    Chunk(
                        document_id=doc_a.id,
                        chunk_index=0,
                        content="Pure dense vector match on architectural storage.",
                        token_count=8,
                        metadata={"run_id": run_id, "role": "semantic", "tenant": "alpha"},
                    ),
                    _basis_embedding(10),
                )
            ],
        )
        # doc_b: lexical rank 1 (h1 weight A + content weight B), semantic rank 4 (orthogonal)
        await adapter.upsert_document(
            doc_b,
            [
                (
                    Chunk(
                        document_id=doc_b.id,
                        chunk_index=0,
                        content=f"Exact lexical hit for {unique_token} and {unique_token}.",
                        token_count=9,
                        metadata={
                            "run_id": run_id,
                            "h1": unique_token,
                            "role": "lexical",
                            "tenant": "alpha",
                        },
                    ),
                    _basis_embedding(20),
                )
            ],
        )
        # doc_c: semantic rank 2 AND lexical rank 2 -> strictly wins balanced RRF (alpha=0.5)
        # because 2/(60+2) > 1/(60+4) + 1/(60+1).
        await adapter.upsert_document(
            doc_c,
            [
                (
                    Chunk(
                        document_id=doc_c.id,
                        chunk_index=0,
                        content=f"Hybrid note mentioning {unique_token} alongside vector search.",
                        token_count=9,
                        metadata={"run_id": run_id, "role": "hybrid", "tenant": "beta"},
                    ),
                    _basis_embedding(10, secondary_axis=11, weight=0.5),
                )
            ],
        )
        # doc_d: semantic rank 3, no lexical match (pushes orthogonal doc_b to semantic rank 4)
        await adapter.upsert_document(
            doc_d,
            [
                (
                    Chunk(
                        document_id=doc_d.id,
                        chunk_index=0,
                        content="Secondary dense vector match without keyword overlap.",
                        token_count=8,
                        metadata={"run_id": run_id, "role": "spacer", "tenant": "alpha"},
                    ),
                    _basis_embedding(10, secondary_axis=12, weight=0.8),
                )
            ],
        )

        query_vec = _basis_embedding(10)
        run_filter = {"run_id": run_id}

        # Balanced RRF (alpha=0.5): doc_c ranks #1 because it scores high in both legs.
        fused = await adapter.hybrid_search(
            unique_token,
            query_vec,
            top_k=4,
            candidate_k=10,
            alpha=0.5,
            ef_search=100,
            metadata_filter=run_filter,
        )
        assert len(fused) == 4
        assert fused[0].metadata["role"] == "hybrid"
        assert fused[0].semantic_score is not None
        assert fused[0].lexical_score is not None
        assert fused[0].rrf_score == pytest.approx(compute_rrf_score(2, 2, alpha=0.5))
        assert fused[1].metadata["role"] == "lexical"
        assert fused[1].rrf_score == pytest.approx(compute_rrf_score(4, 1, alpha=0.5))

        # Semantic-only weighting (alpha=1.0): doc_a leads.
        sem_only = await adapter.hybrid_search(
            unique_token,
            query_vec,
            top_k=4,
            candidate_k=10,
            alpha=1.0,
            metadata_filter=run_filter,
        )
        assert sem_only[0].metadata["role"] == "semantic"
        assert sem_only[0].rrf_score == pytest.approx(compute_rrf_score(1, None, alpha=1.0))

        # Lexical-only weighting (alpha=0.0): doc_b leads.
        lex_only = await adapter.hybrid_search(
            unique_token,
            query_vec,
            top_k=4,
            candidate_k=10,
            alpha=0.0,
            metadata_filter=run_filter,
        )
        assert lex_only[0].metadata["role"] == "lexical"
        assert lex_only[0].rrf_score == pytest.approx(compute_rrf_score(None, 1, alpha=0.0))

        # Metadata pre-filter restricts results strictly to tenant=beta.
        filtered = await adapter.hybrid_search(
            unique_token,
            query_vec,
            top_k=5,
            candidate_k=10,
            alpha=0.5,
            metadata_filter={"run_id": run_id, "tenant": "beta"},
        )
        assert len(filtered) == 1
        assert filtered[0].metadata["tenant"] == "beta"
        assert filtered[0].metadata["role"] == "hybrid"

        # EXPLAIN returns valid JSON plan arrays for both filtered and unfiltered queries.
        plan_filtered = await adapter.explain_hybrid_search(
            unique_token,
            query_vec,
            top_k=4,
            candidate_k=10,
            alpha=0.5,
            ef_search=100,
            metadata_filter=run_filter,
        )
        assert isinstance(plan_filtered, list)
        assert plan_filtered and "Plan" in plan_filtered[0]
        assert "Execution Time" in plan_filtered[0]

        plan_unfiltered = await adapter.explain_hybrid_search(
            unique_token,
            query_vec,
            top_k=4,
            candidate_k=10,
            alpha=0.5,
            ef_search=100,
        )
        assert isinstance(plan_unfiltered, list)
        assert plan_unfiltered and "Plan" in plan_unfiltered[0]
        assert "Execution Time" in plan_unfiltered[0]
    finally:
        for uri in (uri_a, uri_b, uri_c, uri_d):
            await adapter.delete_document(uri)
        await pool.close()
