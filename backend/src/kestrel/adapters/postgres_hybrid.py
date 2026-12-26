"""AsyncPG PostgreSQL adapter implementing halfvec HNSW + GIN hybrid RRF search."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

import asyncpg
from opentelemetry import trace

from kestrel.domain.models import Chunk, DocType, Document, RetrievedCandidate

_tracer = trace.get_tracer("kestrel.adapters.postgres_hybrid")

DEFAULT_EMBEDDING_DIM = 1536
DEFAULT_RRF_K = 60

_UPSERT_DOCUMENT_SQL = """
INSERT INTO documents (id, source_uri, title, doc_type, content_hash, metadata)
VALUES ($1, $2, $3, $4, $5, CAST($6 AS jsonb))
ON CONFLICT (source_uri) DO UPDATE SET
    title = EXCLUDED.title,
    doc_type = EXCLUDED.doc_type,
    content_hash = EXCLUDED.content_hash,
    metadata = EXCLUDED.metadata,
    updated_at = NOW()
RETURNING id, source_uri, title, doc_type, content_hash, metadata, created_at, updated_at
"""

_GET_DOCUMENT_BY_URI_SQL = """
SELECT id, source_uri, title, doc_type, content_hash, metadata, created_at, updated_at
FROM documents
WHERE source_uri = $1
"""

_DELETE_DOCUMENT_SQL = """
DELETE FROM documents
WHERE source_uri = $1
RETURNING id
"""

_DELETE_CHUNKS_BY_DOC_SQL = """
DELETE FROM document_chunks
WHERE document_id = $1
"""

_INSERT_CHUNK_SQL = """
INSERT INTO document_chunks (document_id, chunk_index, content, token_count, embedding, metadata)
VALUES ($1, $2, $3, $4, CAST($5 AS halfvec(1536)), CAST($6 AS jsonb))
"""

_GET_CHUNKS_BY_DOC_SQL = """
SELECT id, document_id, chunk_index, content, token_count, metadata, created_at
FROM document_chunks
WHERE document_id = $1
ORDER BY chunk_index ASC
"""

# Separate static unfiltered and filtered queries so PostgreSQL cleanly chooses
# idx_chunks_embedding_hnsw and idx_chunks_fts_gin without OR-predicate bloat.
_HYBRID_SEARCH_UNFILTERED_SQL = """
WITH semantic AS (
    SELECT
        id,
        document_id,
        content,
        metadata,
        1 - (embedding <=> CAST($1 AS halfvec(1536))) AS semantic_score,
        ROW_NUMBER() OVER (
            ORDER BY embedding <=> CAST($1 AS halfvec(1536)) ASC
        ) AS rank
    FROM document_chunks
    ORDER BY embedding <=> CAST($1 AS halfvec(1536)) ASC
    LIMIT $3
),
lexical AS (
    SELECT
        id,
        document_id,
        content,
        metadata,
        ts_rank_cd(search_vector, plainto_tsquery('english', $2)) AS lexical_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(search_vector, plainto_tsquery('english', $2)) DESC
        ) AS rank
    FROM document_chunks
    WHERE search_vector @@ plainto_tsquery('english', $2)
    ORDER BY lexical_score DESC
    LIMIT $3
),
fused AS (
    SELECT
        COALESCE(s.id, k.id) AS chunk_id,
        COALESCE(s.document_id, k.document_id) AS document_id,
        COALESCE(s.content, k.content) AS content,
        COALESCE(s.metadata, k.metadata) AS metadata,
        s.semantic_score,
        k.lexical_score,
        (
            CAST($4 AS double precision) * COALESCE(1.0 / (60 + s.rank), 0.0) +
            (1.0 - CAST($4 AS double precision)) * COALESCE(1.0 / (60 + k.rank), 0.0)
        ) AS rrf_score
    FROM semantic s
    FULL OUTER JOIN lexical k ON s.id = k.id
)
SELECT chunk_id, document_id, content, metadata, rrf_score, semantic_score, lexical_score
FROM fused
ORDER BY rrf_score DESC, chunk_id ASC
LIMIT $5
"""

_HYBRID_SEARCH_FILTERED_SQL = """
WITH semantic AS (
    SELECT
        id,
        document_id,
        content,
        metadata,
        1 - (embedding <=> CAST($1 AS halfvec(1536))) AS semantic_score,
        ROW_NUMBER() OVER (
            ORDER BY embedding <=> CAST($1 AS halfvec(1536)) ASC
        ) AS rank
    FROM document_chunks
    WHERE metadata @> CAST($6 AS jsonb)
    ORDER BY embedding <=> CAST($1 AS halfvec(1536)) ASC
    LIMIT $3
),
lexical AS (
    SELECT
        id,
        document_id,
        content,
        metadata,
        ts_rank_cd(search_vector, plainto_tsquery('english', $2)) AS lexical_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(search_vector, plainto_tsquery('english', $2)) DESC
        ) AS rank
    FROM document_chunks
    WHERE search_vector @@ plainto_tsquery('english', $2)
      AND metadata @> CAST($6 AS jsonb)
    ORDER BY lexical_score DESC
    LIMIT $3
),
fused AS (
    SELECT
        COALESCE(s.id, k.id) AS chunk_id,
        COALESCE(s.document_id, k.document_id) AS document_id,
        COALESCE(s.content, k.content) AS content,
        COALESCE(s.metadata, k.metadata) AS metadata,
        s.semantic_score,
        k.lexical_score,
        (
            CAST($4 AS double precision) * COALESCE(1.0 / (60 + s.rank), 0.0) +
            (1.0 - CAST($4 AS double precision)) * COALESCE(1.0 / (60 + k.rank), 0.0)
        ) AS rrf_score
    FROM semantic s
    FULL OUTER JOIN lexical k ON s.id = k.id
)
SELECT chunk_id, document_id, content, metadata, rrf_score, semantic_score, lexical_score
FROM fused
ORDER BY rrf_score DESC, chunk_id ASC
LIMIT $5
"""


def _is_real_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def format_halfvec(
    embedding: Sequence[float],
    expected_dim: int = DEFAULT_EMBEDDING_DIM,
) -> str:
    """Validate and format an embedding sequence as a pgvector halfvec text literal."""
    if not _is_real_int(expected_dim) or expected_dim < 1:
        raise ValueError(f"expected_dim must be a positive integer, got {expected_dim!r}.")
    if len(embedding) != expected_dim:
        raise ValueError(f"Expected embedding of dimension {expected_dim}, got {len(embedding)}.")

    formatted_values: list[str] = []
    for idx, raw in enumerate(embedding):
        if isinstance(raw, bool):
            raise ValueError(f"Embedding value at index {idx} must be a finite number, got bool.")
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(
                f"Embedding value at index {idx} must be finite, got {raw!r}."
            )
        formatted_values.append(repr(value))

    return f"[{','.join(formatted_values)}]"


def compute_rrf_score(
    semantic_rank: int | None,
    lexical_rank: int | None,
    *,
    alpha: float = 0.5,
    k: int = DEFAULT_RRF_K,
) -> float:
    """Compute weighted Reciprocal Rank Fusion (RRF) score for semantic and lexical ranks."""
    if isinstance(alpha, bool) or not math.isfinite(alpha) or not (0.0 <= alpha <= 1.0):
        raise ValueError(f"alpha must be a finite float in [0.0, 1.0], got {alpha!r}.")
    if not _is_real_int(k) or k < 1:
        raise ValueError(f"k must be a positive integer, got {k!r}.")

    if semantic_rank is not None and (not _is_real_int(semantic_rank) or semantic_rank < 1):
        raise ValueError(
            f"semantic_rank must be a positive integer or None, got {semantic_rank!r}."
        )
    if lexical_rank is not None and (not _is_real_int(lexical_rank) or lexical_rank < 1):
        raise ValueError(f"lexical_rank must be a positive integer or None, got {lexical_rank!r}.")

    semantic_term = 1.0 / (k + semantic_rank) if semantic_rank is not None else 0.0
    lexical_term = 1.0 / (k + lexical_rank) if lexical_rank is not None else 0.0
    return float(alpha * semantic_term + (1.0 - alpha) * lexical_term)


def _decode_metadata(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, str):
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError(f"Expected JSON object for metadata, got {type(parsed).__name__}.")
        return parsed
    if isinstance(raw, Mapping):
        return dict(raw)
    raise ValueError(f"Unsupported metadata payload type: {type(raw).__name__}.")


def _validate_search_params(
    *,
    top_k: int,
    candidate_k: int,
    alpha: float,
    ef_search: int,
) -> None:
    if not _is_real_int(top_k) or top_k < 1:
        raise ValueError(f"top_k must be a positive integer, got {top_k!r}.")
    if not _is_real_int(candidate_k) or candidate_k < top_k:
        raise ValueError(f"candidate_k ({candidate_k!r}) must be an integer >= top_k ({top_k!r}).")
    if isinstance(alpha, bool) or not math.isfinite(alpha) or not (0.0 <= alpha <= 1.0):
        raise ValueError(f"alpha must be a finite float in [0.0, 1.0], got {alpha!r}.")
    if not _is_real_int(ef_search) or not (1 <= ef_search <= 1000):
        raise ValueError(f"ef_search must be an integer in [1, 1000], got {ef_search!r}.")


def _row_to_document(row: Any) -> Document:
    return Document(
        id=row["id"],
        source_uri=row["source_uri"],
        title=row["title"],
        doc_type=DocType(row["doc_type"]),
        content_hash=row["content_hash"],
        metadata=_decode_metadata(row["metadata"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_chunk(row: Any) -> Chunk:
    return Chunk(
        id=int(row["id"]),
        document_id=row["document_id"],
        chunk_index=int(row["chunk_index"]),
        content=row["content"],
        token_count=int(row["token_count"]),
        metadata=_decode_metadata(row["metadata"]),
        created_at=row["created_at"],
    )


def _row_to_candidate(row: Any) -> RetrievedCandidate:
    semantic_raw = row["semantic_score"]
    lexical_raw = row["lexical_score"]
    return RetrievedCandidate(
        chunk_id=int(row["chunk_id"]),
        document_id=row["document_id"],
        content=row["content"],
        metadata=_decode_metadata(row["metadata"]),
        rrf_score=float(row["rrf_score"]),
        semantic_score=float(semantic_raw) if semantic_raw is not None else None,
        lexical_score=float(lexical_raw) if lexical_raw is not None else None,
    )


class PostgresHybridAdapter:
    """PostgreSQL 17 + pgvector adapter satisfying VectorStorePort."""

    def __init__(
        self,
        pool: asyncpg.Pool,
        embedding_dim: int = DEFAULT_EMBEDDING_DIM,
    ) -> None:
        if not _is_real_int(embedding_dim) or embedding_dim < 1:
            raise ValueError(f"embedding_dim must be a positive integer, got {embedding_dim!r}.")
        self._pool = pool
        self._embedding_dim = embedding_dim

    def _sql_for_dim(self, template: str) -> str:
        if self._embedding_dim == DEFAULT_EMBEDDING_DIM:
            return template
        return template.replace(
            f"halfvec({DEFAULT_EMBEDDING_DIM})",
            f"halfvec({self._embedding_dim})",
        )

    async def get_document_by_uri(self, source_uri: str) -> Document | None:
        """Fetch an indexed document by its canonical source URI."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(_GET_DOCUMENT_BY_URI_SQL, source_uri)
        return _row_to_document(row) if row is not None else None

    async def upsert_document(
        self,
        document: Document,
        chunks: Sequence[tuple[Chunk, Sequence[float]]],
    ) -> Document:
        """Atomically upsert a document and replace all of its embedded chunks."""
        prepared_embeddings = [
            format_halfvec(embedding, expected_dim=self._embedding_dim)
            for _, embedding in chunks
        ]
        doc_metadata_json = json.dumps(document.metadata)
        insert_chunk_sql = self._sql_for_dim(_INSERT_CHUNK_SQL)

        async with self._pool.acquire() as conn, conn.transaction():
            doc_row = await conn.fetchrow(
                _UPSERT_DOCUMENT_SQL,
                document.id,
                document.source_uri,
                document.title,
                document.doc_type.value,
                document.content_hash,
                doc_metadata_json,
            )
            persisted_doc = _row_to_document(doc_row)

            await conn.execute(_DELETE_CHUNKS_BY_DOC_SQL, persisted_doc.id)

            if chunks:
                chunk_rows = [
                    (
                        persisted_doc.id,
                        chunk.chunk_index,
                        chunk.content,
                        chunk.token_count,
                        vec_literal,
                        json.dumps(chunk.metadata),
                    )
                    for (chunk, _), vec_literal in zip(chunks, prepared_embeddings, strict=True)
                ]
                await conn.executemany(insert_chunk_sql, chunk_rows)

        return persisted_doc

    async def delete_document(self, source_uri: str) -> bool:
        """Delete a document (and cascading chunks) by URI; return True if a row was deleted."""
        async with self._pool.acquire() as conn:
            deleted_id = await conn.fetchval(_DELETE_DOCUMENT_SQL, source_uri)
        return deleted_id is not None

    async def get_document_chunks(self, document_id: UUID) -> list[Chunk]:
        """Return all persisted chunks for a document ordered by chunk_index ascending."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(_GET_CHUNKS_BY_DOC_SQL, document_id)
        return [_row_to_chunk(row) for row in rows]

    def _prepare_search_query(
        self,
        query: str,
        embedding: Sequence[float],
        *,
        top_k: int,
        candidate_k: int,
        alpha: float,
        ef_search: int,
        metadata_filter: dict[str, Any] | None,
    ) -> tuple[str, tuple[Any, ...]]:
        _validate_search_params(
            top_k=top_k,
            candidate_k=candidate_k,
            alpha=alpha,
            ef_search=ef_search,
        )
        vec_literal = format_halfvec(embedding, expected_dim=self._embedding_dim)
        if metadata_filter:
            sql = self._sql_for_dim(_HYBRID_SEARCH_FILTERED_SQL)
            params: tuple[Any, ...] = (
                vec_literal,
                query,
                candidate_k,
                alpha,
                top_k,
                json.dumps(metadata_filter),
            )
            return sql, params

        sql = self._sql_for_dim(_HYBRID_SEARCH_UNFILTERED_SQL)
        params = (vec_literal, query, candidate_k, alpha, top_k)
        return sql, params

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
        """Execute single-query hybrid dense + lexical RRF search with SET LOCAL ef_search."""
        sql, params = self._prepare_search_query(
            query,
            embedding,
            top_k=top_k,
            candidate_k=candidate_k,
            alpha=alpha,
            ef_search=ef_search,
            metadata_filter=metadata_filter,
        )

        with _tracer.start_as_current_span("kestrel.postgres.hybrid_search") as span:
            span.set_attribute("db.system", "postgresql")
            span.set_attribute("db.operation.name", "SELECT")
            span.set_attribute("kestrel.top_k", top_k)
            span.set_attribute("kestrel.candidate_k", candidate_k)
            span.set_attribute("kestrel.ef_search", ef_search)
            span.set_attribute("kestrel.alpha", float(alpha))
            span.set_attribute("kestrel.has_filter", bool(metadata_filter))

            async with self._pool.acquire() as conn, conn.transaction():
                await conn.execute(f"SET LOCAL hnsw.ef_search = {int(ef_search)}")
                rows = await conn.fetch(sql, *params)

            candidates = [_row_to_candidate(row) for row in rows]
            span.set_attribute("kestrel.row_count", len(candidates))

        return candidates

    async def explain_hybrid_search(
        self,
        query: str,
        embedding: Sequence[float],
        *,
        top_k: int = 20,
        candidate_k: int = 40,
        alpha: float = 0.5,
        ef_search: int = 100,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Run EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) for the hybrid RRF query."""
        sql, params = self._prepare_search_query(
            query,
            embedding,
            top_k=top_k,
            candidate_k=candidate_k,
            alpha=alpha,
            ef_search=ef_search,
            metadata_filter=metadata_filter,
        )
        explain_sql = f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"

        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(f"SET LOCAL hnsw.ef_search = {int(ef_search)}")
            raw_plan = await conn.fetchval(explain_sql, *params)

        parsed = json.loads(raw_plan) if isinstance(raw_plan, str) else raw_plan
        if not isinstance(parsed, list):
            raise ValueError(f"Expected JSON array from EXPLAIN, got {type(parsed).__name__}.")
        return [dict(item) for item in parsed]
