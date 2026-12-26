# Contributing to Kestrel

Thank you for contributing to Kestrel. This guide covers local setup, code quality checks, commit rules, evaluation gates, and architectural decision records.

## Prerequisites

- **Python 3.12** managed via [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** and `npm`
- **Docker** and Docker Compose v2

## Clone & Hook Setup

Configure the repository commit hook once after cloning:

```bash
git config core.hooksPath .githooks
```

`.githooks/commit-msg` enforces Conventional Commits and blocks `Co-Authored-By:` and AI attribution lines/trailers.

## Local Quickstart

1. Copy environment defaults if needed:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL 17 (`pgvector`), Jaeger, OpenTelemetry Collector, Prometheus, and Grafana:
   ```bash
   docker compose -f infra/docker-compose.yml up -d
   docker compose -f infra/docker-compose.yml ps
   ```
3. Sync backend dependencies and run Alembic migrations:
   ```bash
   cd backend
   uv sync --python 3.12
   uv run alembic upgrade head
   uv run uvicorn kestrel.entrypoints.api_main:app --reload --port 8000
   ```
4. In a second terminal, start the Next.js 15 console:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```

## Quality Checks

Run these checks before opening a pull request (or use the root `Makefile` shortcuts):

```bash
# Backend
cd backend
uv run ruff check .
uv run mypy src
uv run pytest tests/unit -v
uv run pytest -v            # requires running Postgres + migrated schema

# Frontend
cd frontend
npm run lint
npx tsc --noEmit
npm run build
```

## Commit Policy

- **Conventional Commits:** Header format `<type>(<scope>)?: <description>` using types `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, or `revert`.
- **Sole-author hygiene:** Do not add `Co-Authored-By:` trailers or AI attribution lines (`generated with`, `claude`, `anthropic`, `gemini`, `copilot`, `cursor`).

## 4-Layer Evaluation Gate Overview

Changes affecting chunking, retrieval, prompts, or agent routing are validated across four layers (see `plan.md` ADR-004):

1. **Layer 1 (Deterministic, `< 15s`):** `ruff`, `mypy`, unit tests, hexagonal import boundary tests, and SQL/schema checks.
2. **Layer 2 (PR Eval Gate):** Curated 25-case `DeepEval` suite with a pinned judge model (`Faithfulness >= 0.85`, `Context Precision >= 0.80`).
3. **Layer 3 (Nightly / Manual):** Full `RAGAS` sweep and `Promptfoo` prompt-injection red-team suite.
4. **Layer 4 (Infra & Security):** Terraform validation, Helm lint, `kubeconform`, and container image scanning.

Keep `ENABLE_RERANKER=false` unless an ablation demonstrates `> 10%` precision gain on a baseline with `context_precision < 0.75` within the `< 200ms` p95 retrieval SLO.

## Architecture Decision Records (ADRs)

ADRs live in `docs/adr/` (`0001-slug.md`, sequential numbering) once added beyond the baseline decisions in `plan.md`. Create an ADR when a decision is hard to reverse, surprising without context, and the result of a real trade-off.

```markdown
# {Short title of the decision}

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

## Licensing

By contributing to Kestrel, you agree that your contributions will be licensed under the [Apache License, Version 2.0](./LICENSE).
