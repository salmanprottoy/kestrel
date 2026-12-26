# Kestrel

Apache-2.0 open-source, self-hostable **eval-first agentic RAG and Model Context Protocol (MCP) platform** built on PostgreSQL 17 (`pgvector`), Python 3.12, OpenTelemetry GenAI, and Next.js 15.

> **Status:** Milestone M0 complete (repo governance, local Docker Compose observability stack, Python 3.12 backend skeleton with initial `pgvector` Alembic schema, and Next.js 15 console shell). No benchmark results are published yet; metrics will only be added once measured and archived under `artifacts/benchmarks/`.

## Architecture Summary

Kestrel avoids splitting document metadata and vectors across separate databases by using a single PostgreSQL 17 database with `HALFVEC(1536)` HNSW embeddings, `TSVECTOR` GIN lexical search, `JSONB` metadata filtering, and SQL Reciprocal Rank Fusion (RRF).

The backend follows **Hexagonal Architecture (Ports & Adapters)**:

- `domain/` — pure Python/Pydantic models and port protocols (zero framework or database imports).
- `application/` — use cases and corrective RAG orchestration (planned M1/M2).
- `adapters/` — OpenTelemetry/Prometheus telemetry now; PostgreSQL hybrid RRF, LLM, chunker, and optional reranker adapters in M1/M2.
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
make backend-lint     # ruff check . && mypy src
make backend-test     # pytest -v (unit + pgvector integration tests)
make frontend-check   # eslint, tsc --noEmit, next build
make migrate          # alembic upgrade head
make down             # stop Docker Compose stack
```

## Local Service & Observability URLs

| Service | URL | Notes |
| --- | --- | --- |
| Console UI (Next.js 15) | `http://localhost:3000` | Playground, Evals, and Traces views |
| Backend API (FastAPI) | `http://localhost:8000` | `/healthz`, `/readyz`, `/metrics` |
| Jaeger UI | `http://localhost:16686` | Distributed traces |
| Prometheus | `http://localhost:9090` | Scraped metrics |
| Grafana | `http://localhost:3001` | Local dashboards (`admin` / `admin`) |
| OTel Collector | `http://localhost:4317` (gRPC), `:4318` (HTTP), `:13133` (health) | `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` |

## Milestone Status

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Repo governance, Docker Compose + observability, Python 3.12 skeleton + `0001_initial_schema`, Next.js 15 shell | In progress / Bootstrap |
| M1 | Async ingestion, chunker, embeddings, hybrid RRF SQL query | Planned |
| M2 | LangGraph corrective RAG loop, FastMCP tools, end-to-end OTel GenAI spans | Planned |
| M3 | Golden dataset, ablations (`rrf` vs `rrf_rerank`), 4-layer GitHub Actions CI gate | Planned |
| M4 | Live Playground, citation chips, Eval Diff viewer, Playwright smoke check | Planned |
| M5 | Helm chart (`kind` parity) and Terraform module validation | Planned |

## License

Licensed under the [Apache License, Version 2.0](./LICENSE).
