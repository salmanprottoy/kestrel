# Kestrel

Apache-2.0 open-source, self-hostable **eval-first agentic RAG and Model Context Protocol (MCP) platform** built on PostgreSQL 17 (`pgvector`), Python 3.12, OpenTelemetry GenAI, and Next.js 15.

> **Status:** Milestone M1 complete (structural chunker, swappable LLM/embedding adapter with retries and circuit breaker, asyncpg `halfvec` hybrid RRF adapter, `/v1/ingest` and `/v1/search` endpoints, idempotent 120-doc seed script, and archived `pgvector` benchmark evidence). See [`artifacts/benchmarks/pgvector_plan.json`](./artifacts/benchmarks/pgvector_plan.json) for measured M1 metrics.

## Architecture Summary

Kestrel avoids splitting document metadata and vectors across separate databases by using a single PostgreSQL 17 database with `HALFVEC(1536)` HNSW embeddings, `TSVECTOR` GIN lexical search, `JSONB` metadata filtering, and SQL Reciprocal Rank Fusion (RRF).

The backend follows **Hexagonal Architecture (Ports & Adapters)**:

- `domain/` — pure Python/Pydantic models and port protocols (zero framework or database imports).
- `application/` — ingestion and hybrid retrieval use cases (`IngestService`, `HybridQueryService`); corrective RAG loop planned in M2.
- `adapters/` — OpenTelemetry/Prometheus telemetry, structural chunker, swappable LLM/embedding provider, and PostgreSQL hybrid RRF adapter; optional reranker in M2/M3.
- `entrypoints/` — FastAPI HTTP adapter (`api_main.py`) and FastMCP Streamable HTTP adapter (`mcp_main.py`).

See [`plan.md`](./plan.md) for ADRs 001–004, SQL contracts, SLO targets, and the M0–M5 roadmap, and [`CONTEXT.md`](./CONTEXT.md) for domain terminology.

## Repository Layout

```text
kestrel/
├── .github/                  # Issue templates and PR checklist
├── .githooks/commit-msg      # Conventional Commits & sole-author hook
├── backend/                  # uv-managed Python 3.12 FastAPI + FastMCP + Alembic backend
│   ├── alembic/              # Reversible pgvector migrations (0001_initial_schema)
│   ├── src/kestrel/          # domain/, application/, adapters/, entrypoints/
│   └── tests/                # unit/ and integration/ test suites
├── frontend/                 # Next.js 15 (App Router) + TypeScript + Tailwind console
├── infra/                    # Local Docker Compose + OTel/Jaeger/Prometheus/Grafana configs
├── AGENTS.md                 # Instructions for coding agents
├── CONTEXT.md                # Pure domain glossary
├── CONTRIBUTING.md           # Setup, quality checks, PR eval gate, ADR template
├── CODE_OF_CONDUCT.md        # Contributor Covenant v2.1
├── LICENSE                   # Apache License 2.0
├── Makefile                  # Common dev/test shortcuts
├── SECURITY.md               # Disclosure, PII telemetry & prompt-injection policies
└── plan.md                   # Architecture & v0.1.0 blueprint
```

## Quickstart (Local M0 Stack)

### Prerequisites

- Docker & Docker Compose v2
- Python 3.12 via [`uv`](https://docs.astral.sh/uv/)
- Node.js 20+ & `npm`

### 1. Start infrastructure and configure hooks

```bash
git config core.hooksPath .githooks
cp .env.example .env
make up
docker compose -f infra/docker-compose.yml ps
```

### 2. Run migrations and start the backend API

```bash
cd backend
uv sync --python 3.12
uv run alembic upgrade head
uv run uvicorn kestrel.entrypoints.api_main:app --reload --port 8000
```

### 3. Start the Next.js 15 console

```bash
cd frontend
npm install
npm run dev
```

### Common Checks

```bash
make seed               # idempotently seed 120 technical Markdown docs (600 chunks)
make benchmark-pgvector # verify HNSW/GIN query plans, latency, and halfvec storage
make backend-lint       # ruff check . && mypy src
make backend-test       # pytest -v (unit + pgvector integration tests)
make frontend-check     # eslint, tsc --noEmit, next build
make migrate            # alembic upgrade head
make down               # stop Docker Compose stack
```

## Local Service & Observability URLs

| Service | URL | Notes |
| --- | --- | --- |
| Console UI (Next.js 15) | `http://localhost:3000` | Playground, Evals, and Traces views |
| Backend API (FastAPI) | `http://localhost:8000` | `/healthz`, `/readyz`, `/metrics`, `/v1/ingest`, `/v1/search` |
| Jaeger UI | `http://localhost:16686` | Distributed traces |
| Prometheus | `http://localhost:9090` | Scraped metrics |
| Grafana | `http://localhost:3001` | Local dashboards (`admin` / `admin`) |
| OTel Collector | `http://localhost:4317` (gRPC), `:4318` (HTTP), `:13133` (health) | `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` |

## Measured Benchmarks (M1)

Archived in [`artifacts/benchmarks/pgvector_plan.json`](./artifacts/benchmarks/pgvector_plan.json) (PostgreSQL `17.12`, `pgvector` `1.0.0`, `enable_seqscan` untouched on default-planner checks, `m=16`, `ef_construction=64`, `ef_search=100`, `alpha=0.5`, `top_k=5`, `candidate_k=40`):

- **Hybrid RRF latency (50 warm queries after 5 warmups, 120 docs / 600 chunks):** `min=2.119 ms`, `p50=2.407 ms`, `p95=3.122 ms`, `p99=3.264 ms`, `max=3.363 ms` (SLO `< 200.0 ms` p95).
- **Seeded 600-chunk planner note (968.0 KiB heap):** PostgreSQL's default planner chooses `Seq Scan` at 121 heap pages (unfiltered `1.353 ms`, filtered `category=pgvector` `0.336 ms`); a separate rolled-back index-eligibility check (`SET LOCAL enable_seqscan = off`) confirms both `idx_chunks_embedding_hnsw` and `idx_chunks_fts_gin` are selectable (`0.916 ms`).
- **Default-planner scale-crossover proof (10,200 rows, no `enable_seqscan` override):** PostgreSQL naturally selects `idx_bench_scale_embedding_hnsw` and `idx_bench_scale_fts_gin` with zero `Seq Scan` nodes (`0.652 ms` execution).
- **Storage (`vector(1536)` vs `halfvec(1536)`, 600 rows):** `table_incl_toast` (`pg_table_size`) saved `48.87%` (`4960.0 KiB` -> `2536.0 KiB`), `hnsw_index` (`pg_relation_size`) saved `49.92%` (`4808.0 KiB` -> `2408.0 KiB`), and `total_relation` (`pg_total_relation_size`) saved `49.22%` (`9800.0 KiB` -> `4976.0 KiB`); heap-only `pg_relation_size` is unchanged (`40.0 KiB`, `0.0%`) because vectors are TOASTed.

## Milestone Status

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Repo governance, Docker Compose + observability, Python 3.12 skeleton + `0001_initial_schema`, Next.js 15 shell | Complete |
| M1 | Async ingestion, chunker, embeddings, hybrid RRF SQL query, verified query plans & storage metrics | Complete |
| M2 | LangGraph corrective RAG loop, FastMCP tools, end-to-end OTel GenAI spans | Planned |
| M3 | Golden dataset, ablations (`rrf` vs `rrf_rerank`), 4-layer GitHub Actions CI gate | Planned |
| M4 | Live Playground, citation chips, Eval Diff viewer, Playwright smoke check | Planned |
| M5 | Helm chart (`kind` parity) and Terraform module validation | Planned |

## License

Licensed under the [Apache License, Version 2.0](./LICENSE).
