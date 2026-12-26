#!/usr/bin/env python3
"""Benchmark pgvector halfvec HNSW + GIN hybrid RRF query plans, latency, and storage.

Runs an honest 3-part benchmark archived to artifacts/benchmarks/pgvector_plan.json:
1. Live seeded corpus (document_chunks): default-planner EXPLAIN (enable_seqscan=on),
   rolled-back index-eligibility proof (enable_seqscan=off), and 50 warm hybrid queries.
2. Default-planner scale-crossover proof (bench_scale_chunks, ~10,200 rows, ZERO hints):
   proves PostgreSQL naturally selects HNSW and FTS GIN with zero Seq Scan on chunks.
3. Storage comparison (vector(1536) vs halfvec(1536), m=16, ef_construction=64):
   records heap, heap+TOAST (pg_table_size), HNSW index, and total relation bytes.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from kestrel.adapters.llm_provider import DeterministicEmbeddingAdapter  # noqa: E402
from kestrel.adapters.postgres_hybrid import (  # noqa: E402
    PostgresHybridAdapter,
    format_halfvec,
)

DEFAULT_DATABASE_URL = "postgresql://kestrel:kestrel@localhost:5432/kestrel"
OUTPUT_PATH = REPO_ROOT / "artifacts" / "benchmarks" / "pgvector_plan.json"
WARMUP_QUERIES = 5
MEASURED_QUERIES = 50
SLO_P95_MS = 200.0
MIN_DOCUMENTS = 100
MIN_CHUNKS = 300
EMBEDDING_DIM = 1536
SCALE_MULTIPLIER = 17

BENCHMARK_QUERIES: tuple[str, ...] = (
    "pgvector halfvec",
    "pgvector hnsw",
    "PostgreSQL tsvector GIN",
    "reciprocal rank fusion",
    "RAG architecture chunking",
    "FastMCP streamable HTTP",
    "LangGraph corrective RAG",
    "observability Prometheus histogram",
    "OpenTelemetry GenAI span",
    "Kubernetes readiness probe",
    "Helm chart values",
    "Terraform module state",
)

METADATA_FILTER_EXAMPLE: dict[str, Any] = {"category": "pgvector"}
EXPLAIN_QUERY = "pgvector halfvec"

_SCALE_HYBRID_EXPLAIN_SQL = """
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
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
    FROM bench_scale_chunks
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
    FROM bench_scale_chunks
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

_ELIGIBILITY_UNFILTERED_SQL = """
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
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


def _normalize_dsn(raw_url: str) -> str:
    if raw_url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + raw_url.removeprefix("postgresql+asyncpg://")
    return raw_url


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        raise ValueError("Cannot compute percentile of an empty list.")
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return sorted_values[low]
    weight = rank - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


def _parse_explain_payload(raw_value: Any) -> list[dict[str, Any]]:
    parsed = json.loads(raw_value) if isinstance(raw_value, str) else raw_value
    if not isinstance(parsed, list):
        raise TypeError(f"Expected EXPLAIN JSON list, got {type(parsed).__name__}.")
    return [dict(item) for item in parsed]


def _collect_plan_summary(
    plan_payload: list[dict[str, Any]],
    *,
    target_relation: str,
) -> dict[str, Any]:
    node_types: set[str] = set()
    index_names: set[str] = set()
    seq_scan_relations: list[str] = []
    scan_details: list[dict[str, Any]] = []

    def _walk(node: dict[str, Any]) -> None:
        node_type = str(node.get("Node Type", ""))
        if node_type:
            node_types.add(node_type)
        index_name = node.get("Index Name")
        if index_name:
            index_names.add(str(index_name))
        relation_name = node.get("Relation Name")
        if node_type == "Seq Scan" and relation_name:
            seq_scan_relations.append(str(relation_name))
        if node_type.endswith("Scan"):
            scan_details.append(
                {
                    "node_type": node_type,
                    "relation": relation_name,
                    "index_name": index_name,
                    "startup_cost": node.get("Startup Cost"),
                    "total_cost": node.get("Total Cost"),
                    "plan_rows": node.get("Plan Rows"),
                    "actual_rows": node.get("Actual Rows"),
                    "actual_total_time_ms": node.get("Actual Total Time"),
                }
            )
        for child in node.get("Plans", []):
            if isinstance(child, dict):
                _walk(child)

    execution_time_ms: float | None = None
    planning_time_ms: float | None = None
    for entry in plan_payload:
        if "Execution Time" in entry:
            execution_time_ms = float(entry["Execution Time"])
        if "Planning Time" in entry:
            planning_time_ms = float(entry["Planning Time"])
        root_plan = entry.get("Plan")
        if isinstance(root_plan, dict):
            _walk(root_plan)

    return {
        "planning_time_ms": round(planning_time_ms, 3) if planning_time_ms is not None else None,
        "execution_time_ms": round(execution_time_ms, 3) if execution_time_ms is not None else None,
        "node_types": sorted(node_types),
        "index_names": sorted(index_names),
        "seq_scan_relations": sorted(seq_scan_relations),
        "seq_scan_on_target": target_relation in seq_scan_relations,
        "scans": scan_details,
        "raw_plan": plan_payload,
    }


def _pct_savings(baseline_bytes: int, candidate_bytes: int) -> float:
    if baseline_bytes <= 0:
        return 0.0
    return round(((baseline_bytes - candidate_bytes) / baseline_bytes) * 100.0, 2)


def _format_size_metrics(
    *,
    table_name: str,
    vector_type: str,
    heap_bytes: int,
    table_incl_toast_bytes: int,
    hnsw_index_bytes: int,
    total_relation_bytes: int,
) -> dict[str, Any]:
    return {
        "table": table_name,
        "type": vector_type,
        "heap_bytes": heap_bytes,
        "heap_kib": round(heap_bytes / 1024.0, 2),
        "table_incl_toast_bytes": table_incl_toast_bytes,
        "table_incl_toast_kib": round(table_incl_toast_bytes / 1024.0, 2),
        "table_incl_toast_mib": round(table_incl_toast_bytes / (1024.0 * 1024.0), 4),
        "hnsw_index_bytes": hnsw_index_bytes,
        "hnsw_index_kib": round(hnsw_index_bytes / 1024.0, 2),
        "hnsw_index_mib": round(hnsw_index_bytes / (1024.0 * 1024.0), 4),
        "total_relation_bytes": total_relation_bytes,
        "total_relation_kib": round(total_relation_bytes / 1024.0, 2),
        "total_relation_mib": round(total_relation_bytes / (1024.0 * 1024.0), 4),
    }


async def _measure_index_eligibility(
    pool: asyncpg.Pool,
    explain_vec_literal: str,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        tx = conn.transaction()
        await tx.start()
        try:
            await conn.execute("SET LOCAL enable_seqscan = off")
            await conn.execute("SET LOCAL hnsw.ef_search = 100")
            raw_value = await conn.fetchval(
                _ELIGIBILITY_UNFILTERED_SQL,
                explain_vec_literal,
                EXPLAIN_QUERY,
                40,
                0.5,
                5,
            )
            return _collect_plan_summary(
                _parse_explain_payload(raw_value),
                target_relation="document_chunks",
            )
        finally:
            await tx.rollback()


async def _measure_scale_crossover(
    pool: asyncpg.Pool,
    explain_vec_literal: str,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        try:
            await conn.execute("DROP TABLE IF EXISTS bench_scale_chunks")
            await conn.execute(
                f"""
                CREATE TABLE bench_scale_chunks (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    document_id UUID NOT NULL,
                    chunk_index INT NOT NULL,
                    content TEXT NOT NULL,
                    token_count INT NOT NULL,
                    search_vector TSVECTOR GENERATED ALWAYS AS (
                        setweight(to_tsvector('english', COALESCE(metadata->>'h1', '')), 'A') ||
                        setweight(to_tsvector('english', content), 'B')
                    ) STORED,
                    embedding halfvec({EMBEDDING_DIM}) NOT NULL,
                    metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb
                )
                """
            )
            await conn.execute(
                f"""
                INSERT INTO bench_scale_chunks
                    (document_id, chunk_index, content, token_count, embedding, metadata)
                SELECT
                    document_id, chunk_index, content, token_count, embedding, metadata
                FROM document_chunks
                CROSS JOIN generate_series(1, {SCALE_MULTIPLIER})
                """
            )
            await conn.execute(
                """
                CREATE INDEX idx_bench_scale_embedding_hnsw
                ON bench_scale_chunks
                USING hnsw (embedding halfvec_cosine_ops)
                WITH (m = 16, ef_construction = 64)
                """
            )
            await conn.execute(
                """
                CREATE INDEX idx_bench_scale_fts_gin
                ON bench_scale_chunks
                USING gin (search_vector)
                """
            )
            await conn.execute(
                """
                CREATE INDEX idx_bench_scale_metadata_gin
                ON bench_scale_chunks
                USING gin (metadata)
                """
            )
            await conn.execute("ANALYZE bench_scale_chunks")
            scale_rows = int(await conn.fetchval("SELECT COUNT(*) FROM bench_scale_chunks"))
            scale_heap_bytes = int(
                await conn.fetchval("SELECT pg_relation_size('bench_scale_chunks')")
            )
            scale_table_bytes = int(
                await conn.fetchval("SELECT pg_table_size('bench_scale_chunks')")
            )
            scale_total_bytes = int(
                await conn.fetchval("SELECT pg_total_relation_size('bench_scale_chunks')")
            )

            async with conn.transaction():
                # Default planner: enable_seqscan = on (zero planner overrides).
                await conn.execute("SET LOCAL hnsw.ef_search = 100")
                raw_value = await conn.fetchval(
                    _SCALE_HYBRID_EXPLAIN_SQL,
                    explain_vec_literal,
                    EXPLAIN_QUERY,
                    40,
                    0.5,
                    5,
                )
            summary = _collect_plan_summary(
                _parse_explain_payload(raw_value),
                target_relation="bench_scale_chunks",
            )
            return {
                "table": "bench_scale_chunks",
                "multiplier": SCALE_MULTIPLIER,
                "row_count": scale_rows,
                "heap_bytes": scale_heap_bytes,
                "heap_kib": round(scale_heap_bytes / 1024.0, 2),
                "table_incl_toast_bytes": scale_table_bytes,
                "table_incl_toast_mib": round(scale_table_bytes / (1024.0 * 1024.0), 4),
                "total_relation_bytes": scale_total_bytes,
                "total_relation_mib": round(scale_total_bytes / (1024.0 * 1024.0), 4),
                "enable_seqscan_override": False,
                "checks": {
                    "uses_hnsw": "idx_bench_scale_embedding_hnsw" in summary["index_names"],
                    "uses_fts_gin": "idx_bench_scale_fts_gin" in summary["index_names"],
                    "no_seq_scan_on_chunks": not summary["seq_scan_on_target"],
                    "execution_under_slo_ms": (
                        summary["execution_time_ms"] is not None
                        and summary["execution_time_ms"] < SLO_P95_MS
                    ),
                },
                "plan": summary,
            }
        finally:
            await conn.execute("DROP TABLE IF EXISTS bench_scale_chunks")


async def _measure_storage_comparison(pool: asyncpg.Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        try:
            await conn.execute("DROP TABLE IF EXISTS bench_vec_f32")
            await conn.execute("DROP TABLE IF EXISTS bench_vec_f16")

            await conn.execute(
                f"""
                CREATE TABLE bench_vec_f32 (
                    id BIGINT PRIMARY KEY,
                    embedding vector({EMBEDDING_DIM}) NOT NULL
                )
                """
            )
            await conn.execute(
                f"""
                INSERT INTO bench_vec_f32 (id, embedding)
                SELECT id, embedding::vector({EMBEDDING_DIM})
                FROM document_chunks
                """
            )
            await conn.execute(
                """
                CREATE INDEX idx_bench_vec_f32_hnsw
                ON bench_vec_f32
                USING hnsw (embedding vector_cosine_ops)
                WITH (m = 16, ef_construction = 64)
                """
            )
            await conn.execute("ANALYZE bench_vec_f32")

            await conn.execute(
                f"""
                CREATE TABLE bench_vec_f16 (
                    id BIGINT PRIMARY KEY,
                    embedding halfvec({EMBEDDING_DIM}) NOT NULL
                )
                """
            )
            await conn.execute(
                """
                INSERT INTO bench_vec_f16 (id, embedding)
                SELECT id, embedding
                FROM document_chunks
                """
            )
            await conn.execute(
                """
                CREATE INDEX idx_bench_vec_f16_hnsw
                ON bench_vec_f16
                USING hnsw (embedding halfvec_cosine_ops)
                WITH (m = 16, ef_construction = 64)
                """
            )
            await conn.execute("ANALYZE bench_vec_f16")

            f32_row = await conn.fetchrow(
                """
                SELECT
                    COUNT(*) AS row_count,
                    pg_relation_size('bench_vec_f32') AS heap_bytes,
                    pg_table_size('bench_vec_f32') AS table_incl_toast_bytes,
                    pg_relation_size('idx_bench_vec_f32_hnsw') AS hnsw_index_bytes,
                    pg_total_relation_size('bench_vec_f32') AS total_relation_bytes
                FROM bench_vec_f32
                """
            )
            f16_row = await conn.fetchrow(
                """
                SELECT
                    COUNT(*) AS row_count,
                    pg_relation_size('bench_vec_f16') AS heap_bytes,
                    pg_table_size('bench_vec_f16') AS table_incl_toast_bytes,
                    pg_relation_size('idx_bench_vec_f16_hnsw') AS hnsw_index_bytes,
                    pg_total_relation_size('bench_vec_f16') AS total_relation_bytes
                FROM bench_vec_f16
                """
            )
            assert f32_row is not None and f16_row is not None

            f32_heap = int(f32_row["heap_bytes"])
            f32_table = int(f32_row["table_incl_toast_bytes"])
            f32_index = int(f32_row["hnsw_index_bytes"])
            f32_total = int(f32_row["total_relation_bytes"])

            f16_heap = int(f16_row["heap_bytes"])
            f16_table = int(f16_row["table_incl_toast_bytes"])
            f16_index = int(f16_row["hnsw_index_bytes"])
            f16_total = int(f16_row["total_relation_bytes"])

            return {
                "embedding_dim": EMBEDDING_DIM,
                "hnsw_params": {"m": 16, "ef_construction": 64},
                "row_count": int(f16_row["row_count"]),
                "float32": _format_size_metrics(
                    table_name="bench_vec_f32",
                    vector_type=f"vector({EMBEDDING_DIM})",
                    heap_bytes=f32_heap,
                    table_incl_toast_bytes=f32_table,
                    hnsw_index_bytes=f32_index,
                    total_relation_bytes=f32_total,
                ),
                "halfvec": _format_size_metrics(
                    table_name="bench_vec_f16",
                    vector_type=f"halfvec({EMBEDDING_DIM})",
                    heap_bytes=f16_heap,
                    table_incl_toast_bytes=f16_table,
                    hnsw_index_bytes=f16_index,
                    total_relation_bytes=f16_total,
                ),
                "savings_percent": {
                    "heap_bytes_pct": _pct_savings(f32_heap, f16_heap),
                    "table_incl_toast_bytes_pct": _pct_savings(f32_table, f16_table),
                    "hnsw_index_bytes_pct": _pct_savings(f32_index, f16_index),
                    "total_relation_bytes_pct": _pct_savings(f32_total, f16_total),
                },
            }
        finally:
            await conn.execute("DROP TABLE IF EXISTS bench_vec_f32")
            await conn.execute("DROP TABLE IF EXISTS bench_vec_f16")


async def run_benchmark() -> int:
    dsn = _normalize_dsn(os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL))
    llm = DeterministicEmbeddingAdapter(embedding_dim=EMBEDDING_DIM)
    pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=4)
    try:
        adapter = PostgresHybridAdapter(pool, embedding_dim=EMBEDDING_DIM)

        async with pool.acquire() as conn:
            await conn.execute("ANALYZE documents")
            await conn.execute("ANALYZE document_chunks")
            pgvector_version = await conn.fetchval(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            )
            postgres_version = await conn.fetchval("SHOW server_version")
            doc_count = int(await conn.fetchval("SELECT COUNT(*) FROM documents"))
            chunk_count = int(await conn.fetchval("SELECT COUNT(*) FROM document_chunks"))
            chunks_heap_bytes = int(
                await conn.fetchval("SELECT pg_relation_size('document_chunks')")
            )
            chunks_table_bytes = int(
                await conn.fetchval("SELECT pg_table_size('document_chunks')")
            )
            chunks_total_bytes = int(
                await conn.fetchval("SELECT pg_total_relation_size('document_chunks')")
            )
            lexical_match_count = int(
                await conn.fetchval(
                    "SELECT COUNT(*) FROM document_chunks "
                    "WHERE search_vector @@ plainto_tsquery('english', $1)",
                    EXPLAIN_QUERY,
                )
            )

        if doc_count < MIN_DOCUMENTS:
            raise AssertionError(
                f"Expected at least {MIN_DOCUMENTS} documents, found {doc_count}."
            )
        if chunk_count < MIN_CHUNKS:
            raise AssertionError(
                f"Expected at least {MIN_CHUNKS} document_chunks, found {chunk_count}."
            )
        if lexical_match_count < 1:
            raise AssertionError(
                f"EXPLAIN_QUERY {EXPLAIN_QUERY!r} produced 0 lexical matches."
            )

        explain_vec = (await llm.embed([EXPLAIN_QUERY]))[0]
        explain_vec_literal = format_halfvec(explain_vec, expected_dim=EMBEDDING_DIM)

        # Part 1a: Default-planner EXPLAIN on live 600-chunk corpus (no overrides).
        unfiltered_plan_raw = await adapter.explain_hybrid_search(
            EXPLAIN_QUERY,
            explain_vec,
            top_k=5,
            candidate_k=40,
            alpha=0.5,
            ef_search=100,
        )
        filtered_plan_raw = await adapter.explain_hybrid_search(
            EXPLAIN_QUERY,
            explain_vec,
            top_k=5,
            candidate_k=40,
            alpha=0.5,
            ef_search=100,
            metadata_filter=METADATA_FILTER_EXAMPLE,
        )
        unfiltered_summary = _collect_plan_summary(
            unfiltered_plan_raw, target_relation="document_chunks"
        )
        filtered_summary = _collect_plan_summary(
            filtered_plan_raw, target_relation="document_chunks"
        )

        # Part 1b: Rolled-back index-eligibility check on document_chunks.
        eligibility_summary = await _measure_index_eligibility(pool, explain_vec_literal)
        eligibility_checks = {
            "uses_hnsw": "idx_chunks_embedding_hnsw" in eligibility_summary["index_names"],
            "uses_fts_gin": "idx_chunks_fts_gin" in eligibility_summary["index_names"],
            "no_seq_scan_on_chunks": not eligibility_summary["seq_scan_on_target"],
        }

        # Part 1c: 50 warm hybrid RRF queries (after 5 warmups).
        query_embeddings = await llm.embed(list(BENCHMARK_QUERIES))
        query_pairs = list(zip(BENCHMARK_QUERIES, query_embeddings, strict=True))

        for i in range(WARMUP_QUERIES):
            query, vec = query_pairs[i % len(query_pairs)]
            await adapter.hybrid_search(
                query,
                vec,
                top_k=5,
                candidate_k=40,
                alpha=0.5,
                ef_search=100,
            )

        latencies_ms: list[float] = []
        result_counts: list[int] = []
        for i in range(MEASURED_QUERIES):
            query, vec = query_pairs[i % len(query_pairs)]
            start = time.perf_counter()
            rows = await adapter.hybrid_search(
                query,
                vec,
                top_k=5,
                candidate_k=40,
                alpha=0.5,
                ef_search=100,
            )
            latencies_ms.append((time.perf_counter() - start) * 1000.0)
            result_counts.append(len(rows))

        sorted_latencies = sorted(latencies_ms)
        latency_stats = {
            "warmup_queries": WARMUP_QUERIES,
            "measured_queries": MEASURED_QUERIES,
            "top_k": 5,
            "candidate_k": 40,
            "alpha": 0.5,
            "ef_search": 100,
            "min_ms": round(sorted_latencies[0], 3),
            "p50_ms": round(_percentile(sorted_latencies, 50.0), 3),
            "p95_ms": round(_percentile(sorted_latencies, 95.0), 3),
            "p99_ms": round(_percentile(sorted_latencies, 99.0), 3),
            "max_ms": round(sorted_latencies[-1], 3),
            "mean_ms": round(sum(sorted_latencies) / len(sorted_latencies), 3),
            "slo_p95_ms": SLO_P95_MS,
            "slo_p95_passed": _percentile(sorted_latencies, 95.0) < SLO_P95_MS,
            "min_results": min(result_counts),
            "max_results": max(result_counts),
        }

        # Part 2: Default-planner scale-crossover proof (~10,200 rows, zero hints).
        scale_crossover = await _measure_scale_crossover(pool, explain_vec_literal)

        # Part 3: Storage proof comparing float32 vector vs halfvec.
        storage = await _measure_storage_comparison(pool)

        report: dict[str, Any] = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "postgres_version": str(postgres_version),
            "pgvector_version": str(pgvector_version),
            "explain_config": {
                "query": EXPLAIN_QUERY,
                "lexical_match_count_seeded": lexical_match_count,
                "metadata_filter": METADATA_FILTER_EXAMPLE,
                "top_k": 5,
                "candidate_k": 40,
                "alpha": 0.5,
                "ef_search": 100,
            },
            "seeded_corpus": {
                "documents": doc_count,
                "document_chunks": chunk_count,
                "heap_bytes": chunks_heap_bytes,
                "heap_kib": round(chunks_heap_bytes / 1024.0, 2),
                "table_incl_toast_bytes": chunks_table_bytes,
                "table_incl_toast_kib": round(chunks_table_bytes / 1024.0, 2),
                "total_relation_bytes": chunks_total_bytes,
                "total_relation_kib": round(chunks_total_bytes / 1024.0, 2),
                "default_planner_unfiltered": unfiltered_summary,
                "default_planner_metadata_filtered": filtered_summary,
                "index_eligibility_check": {
                    "enable_seqscan_override": True,
                    "rolled_back": True,
                    "checks": eligibility_checks,
                    "plan": eligibility_summary,
                },
            },
            "latency": latency_stats,
            "scale_crossover_proof": scale_crossover,
            "storage_comparison": storage,
        }

        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        print(
            f"seeded: documents={doc_count} chunks={chunk_count} "
            f"heap_kib={round(chunks_heap_bytes / 1024.0, 2)} "
            f"lexical_matches={lexical_match_count} "
            f"postgres={postgres_version} pgvector={pgvector_version}"
        )
        print(
            f"seeded_default_unfiltered: indexes={unfiltered_summary['index_names']} "
            f"seq_scans={unfiltered_summary['seq_scan_relations']} "
            f"exec_ms={unfiltered_summary['execution_time_ms']}"
        )
        print(
            f"seeded_default_filtered: indexes={filtered_summary['index_names']} "
            f"seq_scans={filtered_summary['seq_scan_relations']} "
            f"exec_ms={filtered_summary['execution_time_ms']}"
        )
        print(
            f"index_eligibility_checks: {json.dumps(eligibility_checks)} "
            f"indexes={eligibility_summary['index_names']} "
            f"exec_ms={eligibility_summary['execution_time_ms']}"
        )
        print(
            f"latency_ms: min={latency_stats['min_ms']} p50={latency_stats['p50_ms']} "
            f"p95={latency_stats['p95_ms']} p99={latency_stats['p99_ms']} "
            f"max={latency_stats['max_ms']}"
        )
        print(
            f"scale_crossover ({scale_crossover['row_count']} rows, default planner): "
            f"checks={json.dumps(scale_crossover['checks'])} "
            f"indexes={scale_crossover['plan']['index_names']} "
            f"seq_scans={scale_crossover['plan']['seq_scan_relations']} "
            f"exec_ms={scale_crossover['plan']['execution_time_ms']}"
        )
        sp = storage["savings_percent"]
        print(
            f"storage halfvec vs float32 savings: "
            f"heap={sp['heap_bytes_pct']}% "
            f"table_incl_toast={sp['table_incl_toast_bytes_pct']}% "
            f"hnsw_index={sp['hnsw_index_bytes_pct']}% "
            f"total_relation={sp['total_relation_bytes_pct']}%"
        )

        failed_eligibility = [name for name, ok in eligibility_checks.items() if not ok]
        if failed_eligibility:
            print(
                f"ERROR: index eligibility verification failed: {failed_eligibility}",
                file=sys.stderr,
            )
            return 1
        failed_scale = [name for name, ok in scale_crossover["checks"].items() if not ok]
        if failed_scale:
            print(
                f"ERROR: scale-crossover default planner checks failed: {failed_scale}",
                file=sys.stderr,
            )
            return 1
        if not latency_stats["slo_p95_passed"]:
            print(
                f"ERROR: p95 latency {latency_stats['p95_ms']}ms exceeded {SLO_P95_MS}ms SLO",
                file=sys.stderr,
            )
            return 1
        return 0
    finally:
        await pool.close()


def main() -> int:
    return asyncio.run(run_benchmark())


if __name__ == "__main__":
    raise SystemExit(main())
