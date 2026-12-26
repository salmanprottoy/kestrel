# ADR-0001: Unified PostgreSQL (`pgvector halfvec` + GIN + RRF)

**Status:** accepted

## Context

Running PostgreSQL for document metadata and ACLs alongside a dedicated vector database introduces dual-write synchronization bugs, eventual consistency during deletes, and extra stateful workloads to operate and back up in Kubernetes.

## Considered Options

1. Separate Qdrant or Chroma cluster synced asynchronously from PostgreSQL.
2. Unified PostgreSQL 17 using `HALFVEC(1536)` + HNSW, `TSVECTOR` GIN lexical search, `JSONB` metadata filtering, and SQL Reciprocal Rank Fusion (RRF, `k=60`).

## Decision

Standardize on unified PostgreSQL 17 (`halfvec(1536)` + GIN + RRF CTE) as the single transactional retrieval engine (`backend/alembic/versions/0001_initial_schema.py`, `backend/src/kestrel/adapters/postgres_hybrid.py`).

To avoid planner confusion with optional predicates, unfiltered and `JSONB` `@>` metadata-filtered queries execute as separate static SQL CTE constants with `SET LOCAL hnsw.ef_search` (defaulting to `100`; `/v1/search` accepts values from `1` to `1000`).

## Measured Evidence

Archived in [`artifacts/benchmarks/pgvector_plan.json`](../../artifacts/benchmarks/pgvector_plan.json) (PostgreSQL `17.12`, `pgvector` `1.0.0`, `m=16`, `ef_construction=64`, `600` seeded chunks):

- **Storage (`vector(1536)` vs `halfvec(1536)`):**
  - `hnsw_index` (`pg_relation_size`): `4808.0 KiB` -> `2408.0 KiB` (**49.92% savings**)
  - `table_incl_toast` (`pg_table_size`): `4960.0 KiB` -> `2536.0 KiB` (**48.87% savings**)
  - `total_relation` (`pg_total_relation_size`): `9800.0 KiB` -> `4976.0 KiB` (**49.22% savings**)
- **Scale-crossover plan (10,200 rows, default planner, no `enable_seqscan` override):** naturally selects `idx_bench_scale_embedding_hnsw` and `idx_bench_scale_fts_gin` with zero `Seq Scan` nodes (`0.652 ms`).
- **Warm hybrid RRF latency (50 queries):** `p50=2.407 ms`, `p95=3.122 ms`, `p99=3.264 ms` (SLO `< 200 ms`).

## Consequences

- **Gained:** ACID consistency across document updates and cascading deletes, ~50% vector index and TOAST storage savings via `halfvec`, zero cross-network sync lag, and exact `JSONB` pre-filtering in one query.
- **Given up:** At larger single-table scales (partitioning threshold pending measurement beyond the archived 10,200-row scale test), memory limits will require partitioning or dedicated sharded vector storage.
