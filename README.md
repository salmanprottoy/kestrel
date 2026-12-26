# Kestrel

Apache-2.0 open-source, self-hostable **eval-first agentic RAG and Model Context Protocol (MCP) platform** built on PostgreSQL 17 (`pgvector`), Python 3.12, OpenTelemetry GenAI, and Next.js 15.

> **Status:** Milestone M2 complete (LangGraph corrective RAG workflow with bounded retries and abstention, conditional cross-encoder reranker adapter, grounded citation/prompt-injection guardrails, `/v1/query` JSON/SSE and `/v1/documents/{id}/chunks` HTTP endpoints, FastMCP Streamable HTTP `:8001/mcp` tools, and verified non-PII distributed traces in Jaeger). See [`artifacts/benchmarks/pgvector_plan.json`](./artifacts/benchmarks/pgvector_plan.json) for M1 metrics and [`artifacts/benchmarks/m2_trace_proof.json`](./artifacts/benchmarks/m2_trace_proof.json) for M2 trace proof.

## Architecture Summary

Kestrel avoids splitting document metadata and vectors across separate databases by using a single PostgreSQL 17 database with `HALFVEC(1536)` HNSW embeddings, `TSVECTOR` GIN lexical search, `JSONB` metadata filtering, and SQL Reciprocal Rank Fusion (RRF).

The backend follows **Hexagonal Architecture (Ports & Adapters)**:

- `domain/` — pure Python/Pydantic models and port protocols (zero framework or database imports).
- `application/` — ingestion, hybrid retrieval, and corrective RAG use cases (`IngestService`, `HybridQueryService`, `AgentWorkflow`, grounded citation/prompt guardrails).
- `adapters/` — OpenTelemetry/Prometheus telemetry, structural chunker, swappable LLM/embedding provider, optional cross-encoder reranker (`ENABLE_RERANKER=false` by default), and PostgreSQL hybrid RRF adapter with non-PII spans.
- `entrypoints/` — FastAPI HTTP adapter (`api_main.py`, `:8000`) and FastMCP Streamable HTTP adapter (`mcp_main.py`, `:8001/mcp`).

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
make run-api            # start FastAPI HTTP server on :8000
make run-mcp            # start FastMCP Streamable HTTP server on :8001/mcp
make verify-m2-trace    # verify unified Jaeger traces and zero-PII canary audit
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
| Backend API (FastAPI) | `http://localhost:8000` | `/healthz`, `/readyz`, `/metrics`, `/v1/ingest`, `/v1/search`, `/v1/query` (JSON & SSE), `/v1/documents/{id}/chunks` |
| MCP Server (FastMCP) | `http://localhost:8001/mcp` | Streamable HTTP tools: `kestrel_status`, `search_knowledge_base`, `inspect_document_chunks`, `ask_grounded_agent` |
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

## Measured Trace & PII Audit Proof (M2)

Archived in [`artifacts/benchmarks/m2_trace_proof.json`](./artifacts/benchmarks/m2_trace_proof.json) (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false`, `FASTMCP_TELEMETRY_MODE=native`):

- **FastMCP unified trace (`debb6fd32d30e75bb1b3f76446ec24b8`):** `tools/call ask_grounded_agent` (`gen_ai.operation.name=execute_tool`, `gen_ai.tool.name=ask_grounded_agent`) propagated context into `kestrel.agent.run`, `kestrel.agent.retrieve`, `kestrel.agent.reformulate`, `kestrel.agent.generate`, `kestrel.hybrid_search`, and `kestrel.postgres.hybrid_search` under the same `traceID` (`grounded=true`, `5` citations, `2` attempts).
- **FastAPI unified trace (`b83a34958509117d4b8debbf6ce0df8b`):** `POST /v1/query` propagated context into `kestrel.agent.run`, `kestrel.agent.retrieve`, `kestrel.agent.reformulate`, `kestrel.agent.generate`, `kestrel.hybrid_search`, and `kestrel.postgres.hybrid_search` under the same `traceID`. SSE streaming (`step`, `answer`, `done`) and unanswerable abstention (`below_confidence_floor`) also verified.
- **PII leak audit:** `22` Jaeger traces scanned across all span tags, log fields, and process tags for 3 query canaries (`CANARY_MCP_SEARCH_6104`, `CANARY_PII_7291`, `CANARY_API_8342`) and 3 cited chunk-excerpt prefixes; `pii_leak_count=0`.

## Milestone Status

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Repo governance, Docker Compose + observability, Python 3.12 skeleton + `0001_initial_schema`, Next.js 15 shell | Complete |
| M1 | Async ingestion, chunker, embeddings, hybrid RRF SQL query, verified query plans & storage metrics | Complete |
| M2 | LangGraph corrective RAG loop, FastMCP tools, end-to-end OTel GenAI spans | Complete |
| M3 | Golden dataset, ablations (`rrf` vs `rrf_rerank`), 4-layer GitHub Actions CI gate | Planned |
| M4 | Live Playground, citation chips, Eval Diff viewer, Playwright smoke check | Planned |
| M5 | Helm chart (`kind` parity) and Terraform module validation | Planned |

## License

Licensed under the [Apache License, Version 2.0](./LICENSE).
