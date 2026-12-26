# Contributing to Kestrel

Thanks for helping improve Kestrel! Contributions — bug reports, feature ideas, retrieval benchmarks, documentation updates, tests, and pull requests — are welcome.

Please read our [Code of Conduct](CODE_OF_CONDUCT.md) before participating. For security, prompt-injection, or PII telemetry leak issues, report privately following [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Prerequisites

- **Docker & Docker Compose v2** (for PostgreSQL 17 + `pgvector`, Jaeger, OTel Collector, Prometheus, Grafana, and integration/eval suites)
- **Python 3.12** managed via [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** and `npm`
- Optional: **Helm 3.18+**, **Terraform >= 1.5**, **`kubectl`**, and **[`kind`](https://kind.sigs.k8s.io/)** (for Kubernetes parity checks)

## Getting Started

Fork and clone the repository, configure the commit hook once, and start the local €0 stack:

```bash
git clone https://github.com/<your-username>/kestrel.git
cd kestrel
git config core.hooksPath .githooks
cp .env.example .env
make up
```

Then migrate, seed the 120-document technical corpus, and run the backend and console:

```bash
# Terminal 1 — backend API (:8000)
cd backend
uv sync --python 3.12
uv run alembic upgrade head
uv run python ../scripts/seed_corpus.py
uv run uvicorn kestrel.entrypoints.api_main:app --reload --port 8000

# Terminal 2 — optional FastMCP server (:8001/mcp)
make run-mcp

# Terminal 3 — Next.js 15 console (:3000)
cd frontend
npm install
npm run dev
```

`.githooks/commit-msg` enforces Conventional Commits and blocks `Co-Authored-By:` and AI attribution lines/trailers.

## Raising Issues and Finding Work

- **Bug report:** open a [Bug report](https://github.com/salmanprottoy/kestrel/issues/new?template=bug_report.yml) with reproduction steps, expected vs. actual behavior, and sanitized logs (never paste secrets or private documents).
- **Feature request:** open a [Feature request](https://github.com/salmanprottoy/kestrel/issues/new?template=feature_request.yml) explaining the problem first and noting any API, MCP, schema, or eval impacts.
- **Security vulnerability:** report privately via [GitHub Security Advisories](https://github.com/salmanprottoy/kestrel/security/advisories/new) or see [SECURITY.md](SECURITY.md).
- **Finding work:** browse [open GitHub Issues](https://github.com/salmanprottoy/kestrel/issues). Good contribution areas include:
  - Live neural cross-encoder ablation (`sentence-transformers`) against `scripts/run_ablation.py` (ADR-0003)
  - Built-in API authentication and per-tenant rate limiting
  - Chromium Playwright E2E browser suite for `/` , `/evals`, and `/traces`
  - Live AWS EKS + RDS PostgreSQL 17 deployment runbook and validation
  - Additional golden dataset cases or PDF extraction adapters

## Pull Request Workflow

Keep each pull request focused on one narrow vertical slice:

1. Read [`CONTEXT.md`](CONTEXT.md) and any relevant ADRs under [`docs/adr/`](docs/adr/) before changing terminology or architecture.
2. Branch from `main` (for example, `feat/api-auth` or `fix/chunk-boundary`).
3. Write a reproducing or failing test first, then implement the minimal change to pass.
4. Run the relevant verification layers below before opening your PR.
5. Update `docs/adr/`, `CONTEXT.md`, `README.md`, or `.env.example` in the same PR when behavior or contracts change.
6. Commit using Conventional Commits (`<type>(<scope>)?: <description>` using `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, or `revert`). Do **not** add `Co-Authored-By:` or AI attribution trailers.

## Verification & Test Layers

Changes are gated across four CI layers (see [`docs/adr/0004-four-layer-ci-regression-gates.md`](docs/adr/0004-four-layer-ci-regression-gates.md)):

| Layer / Target | Command | What It Verifies |
| --- | --- | --- |
| Backend lint & types | `make backend-lint` | `ruff check .` and `mypy --strict src` (Layer 1 CI also runs `cd backend && uv run ruff check ../scripts`) |
| Backend tests | `make backend-test` | Unit, hexagonal import boundary, `pgvector` integration, eval gate, and red-team suites |
| Frontend checks | `make frontend-check` | ESLint, `tsc --noEmit`, and `next build` |
| Layer 2 PR eval gate | `make eval-gate` | 25-case curated eval subset + intentional degradation regression test |
| Layer 3 full sweep | `make ragas-sweep` | 54-case sweep archived to `artifacts/benchmarks/ragas_sweep.json` |
| Layer 3 red-team | `make redteam` | Prompt-injection escaping, citation binding, ACL filtering, PII suppression |
| Retrieval ablation | `make ablation` | 5-profile ADR-0003 ablation -> `artifacts/benchmarks/ablation.json` |
| pgvector query plans | `make benchmark-pgvector` | `EXPLAIN (ANALYZE, BUFFERS)`, warm p95 latency, `vector` vs `halfvec` storage |
| Trace & PII proof | `make verify-m2-trace` | Live FastMCP + FastAPI Jaeger traces & canary PII leak audit (spawns temporary servers on `:8000`/`:8001`; stop existing ones first) |
| Console smoke check | `make verify-m4-console` | Live API/SSE, `/v1/evals/summary`, `/v1/traces/recent`, SSR/WCAG landmarks (spawns temporary servers on `:8000`/`:3000`; stop existing ones first) |
| Container builds | `make docker-build` | Non-root (`10001:10001`) multi-stage backend and UI images |
| Helm lint | `make helm-lint` | `helm lint` (default + `values-kind.yaml`) and template render |
| Terraform validate | `make terraform-validate` | `terraform fmt -check` and `terraform validate` (`dev` + `prod`) |
| Local `kind` parity | `make kind-verify` | Ephemeral `kind` cluster deploy, rolling upgrade, HTTP probes, and cleanup |

## Code & Guardrail Standards

- **Hexagonal boundary:** `backend/src/kestrel/domain/` must never import from `adapters/`, `entrypoints/`, FastAPI, FastMCP, LangGraph, SQLAlchemy, or `asyncpg` (enforced by `backend/tests/unit/test_domain.py`).
- **PII telemetry default:** Keep `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` by default; never emit raw prompts, filter values, or chunk bodies in spans or logs.
- **Earned reranking (ADR-0003):** Keep `ENABLE_RERANKER=false` unless an archived ablation under `artifacts/benchmarks/` proves `> 10%` precision gain on a baseline with `context_precision < 0.75` within the `< 200ms` p95 retrieval SLO.
- **No fabricated metrics:** Publish only measured numbers archived under `artifacts/benchmarks/`.

## Architecture Decision Records (ADRs)

Standalone ADRs live in [`docs/adr/`](docs/adr/) (`0001-slug.md`, sequential numbering). Create one when a decision is hard to reverse, surprising without context, and the result of a real trade-off:

```markdown
# ADR-NNNN: {Short title of the decision}

**Status:** proposed | accepted | deprecated | superseded by ADR-NNNN

## Context
What problem or constraint prompted this decision?

## Considered Options
1. Option A
2. Option B

## Decision
What did we decide and why?

## Consequences
Key trade-offs, operational effects, or follow-up work.
```

## Pull Request Checklist

- [ ] Hexagonal boundary preserved (`domain/` stays pure).
- [ ] Alembic migrations (if any) are reversible (`upgrade` and `downgrade` tested).
- [ ] No unmeasured benchmark numbers added; `ENABLE_RERANKER` stays `false` unless earned.
- [ ] `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` remains default with zero PII leakage.
- [ ] Relevant verification layers pass locally.
- [ ] Sole-author Conventional Commits with no `Co-Authored-By:` or AI attribution trailers.

## Licensing

By contributing to Kestrel, you agree that your contributions will be licensed under the [Apache License, Version 2.0](./LICENSE).
