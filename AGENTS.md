# AGENTS.md

Instructions for coding agents working in this repository (`kestrel`).

## Context Pointers

- [`CONTEXT.md`](./CONTEXT.md) — read when naming entities, writing docs, or modeling domain concepts (canonical glossary and avoided synonyms).
- [`docs/adr/`](./docs/adr/) — read when revisiting storage, MCP transport, reranker gating, or CI layer trade-offs (`0001`–`0004`).
- [`plan.md`](./plan.md) — read for the original v0.1.0 architecture blueprint, SQL contracts, SLOs, and M0–M5 milestone history.

## Architecture Boundary

Backend code uses Hexagonal Architecture under `backend/src/kestrel/`:

- `domain/` contains pure Python/Pydantic domain models and port protocols only. Keep it free of imports from `adapters/`, `entrypoints/`, FastAPI, FastMCP, LangGraph, SQLAlchemy, and `asyncpg`.
- `application/` orchestrates use cases against domain ports.
- `adapters/` implements ports (PostgreSQL, LLM providers, reranker, chunker, telemetry, eval metrics).
- `entrypoints/` exposes HTTP (`api_main.py`) and MCP Streamable HTTP (`mcp_main.py`).

`backend/tests/unit/test_domain.py` enforces the `domain/` import boundary.

## Commit Hygiene

- Sole-author commits only: `Salman Prottoy <salman.prottoy@gmail.com>`.
- Configure hooks once per clone: `git config core.hooksPath .githooks`.
- `.githooks/commit-msg` enforces Conventional Commits (`<type>(<scope>)?: <description>`) and rejects `Co-Authored-By:` or AI attribution lines/trailers.

## Telemetry & Evaluation Guardrails

- Keep `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` by default so raw prompts and document bodies stay out of exported telemetry.
- Keep `ENABLE_RERANKER=false` by default; enable only after an ablation proves `> 10%` precision gain on a baseline with `context_precision < 0.75` within the `< 200ms` p95 retrieval SLO (`docs/adr/0003-earned-cross-encoder-reranking.md`).
- Publish only measured metrics archived under `artifacts/benchmarks/`. Leave unmeasured results blank or explicitly labeled pending.

## Verification Commands

```bash
# Local infra stack (Postgres 17 + pgvector, Jaeger, OTel Collector, Prometheus, Grafana)
docker compose -f infra/docker-compose.yml up -d
docker compose -f infra/docker-compose.yml ps

# Database migrations (requires running Postgres)
cd backend && uv run alembic upgrade head
cd backend && uv run alembic downgrade base && uv run alembic upgrade head

# Backend checks (Python 3.12 via uv)
cd backend && uv run ruff check . && uv run ruff check ../scripts
cd backend && uv run mypy src
cd backend && uv run pytest tests/unit -v
cd backend && uv run pytest -v          # includes pgvector integration, eval gate & red-team

# Frontend checks (Next.js 15)
cd frontend && npm run lint && npx tsc --noEmit && npm run build
```

Root `Makefile` shortcuts: `make up`, `make down`, `make migrate`, `make seed`, `make backend-lint`, `make backend-test`, `make frontend-check`, `make eval-gate`, `make redteam`, `make ablation`, `make helm-lint`, `make terraform-validate`.
