## Summary

<!-- Briefly explain what this PR changes and why. -->

## Linked Issue

<!-- Closes # -->

## Checklist

- [ ] **Hexagonal boundary:** `backend/src/kestrel/domain/` has zero imports from `adapters/`, `entrypoints/`, FastAPI, FastMCP, LangGraph, SQLAlchemy, or `asyncpg`.
- [ ] **Schema & migrations:** Alembic migrations (if any) are reversible (`upgrade` and `downgrade` tested) and use `CREATE INDEX CONCURRENTLY` where appropriate.
- [ ] **Eval & reranker discipline:** No unmeasured benchmark numbers added; `ENABLE_RERANKER` remains `false` unless earned via archived ablation under `artifacts/benchmarks/`.
- [ ] **PII telemetry check:** `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` remains the default; no raw prompts or document bodies leaked into exported spans or logs.
- [ ] **Commit hygiene:** Sole-author Conventional Commits with no `Co-Authored-By:` or AI attribution trailers.

## Verification Evidence

<!-- Paste exact commands run and summarize results (ruff, mypy, pytest, alembic, eslint, tsc, build, compose ps). -->
```text
```
