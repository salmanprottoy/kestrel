# Kestrel

Apache-2.0 open-source, self-hostable **eval-first agentic RAG and Model Context Protocol (MCP) platform** built on PostgreSQL 17 (`pgvector`), Python 3.12, OpenTelemetry GenAI, and Next.js 15.

> **Status:** Milestone M4 complete (live Next.js 15 streaming Query Playground with citation chips and expandable document chunk inspector, Eval Diff Console with interactive baseline-vs-candidate ablation diffs and honest ADR-003/pgvector/RAGAS cards, PII-safe Jaeger Trace Waterfall Inspector, read-only `/v1/evals/summary` and `/v1/traces/recent` API endpoints, and `scripts/verify_m4_console.py` live smoke verification). See [`artifacts/benchmarks/pgvector_plan.json`](./artifacts/benchmarks/pgvector_plan.json) for M1 metrics, [`artifacts/benchmarks/m2_trace_proof.json`](./artifacts/benchmarks/m2_trace_proof.json) for M2 trace proof, [`artifacts/benchmarks/ablation.json`](./artifacts/benchmarks/ablation.json) for M3 ablation results, and [`artifacts/benchmarks/ragas_sweep.json`](./artifacts/benchmarks/ragas_sweep.json) for the M3 54-case sweep.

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
make verify-m4-console  # smoke-verify live M4 API, SSE, Jaeger proxy, and Next.js SSR landmarks
make ablation           # run 5-profile ADR-003 ablation -> artifacts/benchmarks/ablation.json
make eval-gate          # run 25-case Layer 2 PR gate + degradation regression test
make ragas-sweep        # run 54-case Layer 3 sweep -> artifacts/benchmarks/ragas_sweep.json
make redteam            # run offline/live prompt-injection, ACL, and PII red-team tests
make backend-lint       # ruff check . && mypy src
make backend-test       # pytest -v (unit + pgvector integration tests)
make frontend-check     # eslint, tsc --noEmit, next build
make migrate            # alembic upgrade head
make down               # stop Docker Compose stack
```

## Local Service & Observability URLs

| Service | URL | Notes |
| --- | --- | --- |
| Console UI (Next.js 15) | `http://localhost:3000` | Live Playground (`/`), Eval Diff Console (`/evals`), and Trace Waterfall Inspector (`/traces`) |
| Backend API (FastAPI) | `http://localhost:8000` | `/healthz`, `/readyz`, `/metrics`, `/v1/ingest`, `/v1/search`, `/v1/query` (JSON & SSE), `/v1/documents/{id}/chunks`, `/v1/evals/summary`, `/v1/traces/recent` |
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

## Measured Ablation & Evaluation Results (M3)

Archived in [`artifacts/benchmarks/ablation.json`](./artifacts/benchmarks/ablation.json) (`54` golden cases, `44` answerable / `10` unanswerable, `120` docs / `600` chunks, PostgreSQL `17.12`, `DeterministicEmbeddingAdapter`, `judge_mode="deterministic"`):

| Profile | `alpha` | `ef_search` | Reranker | Faithfulness | Context Precision | Context Recall | Abstention Acc. | p50 (ms) | p95 (ms) | Gate |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `dense_only` | `1.0` | `100` | `false` | `0.7395` | `0.9921` | `0.9886` | `0.0000` | `2.513` | `3.153` | FAIL |
| `hybrid_rrf_default` | `0.5` | `100` | `false` | `0.8833` | `0.9952` | `0.9886` | `1.0000` | `2.235` | `2.831` | PASS |
| `hybrid_rrf_ef40` | `0.5` | `40` | `false` | `0.8833` | `0.9952` | `0.9886` | `1.0000` | `2.185` | `3.071` | PASS |
| `hybrid_rrf_alpha70` | `0.7` | `100` | `false` | `0.7414` | `0.9952` | `0.9886` | `0.0000` | `2.313` | `3.174` | FAIL |
| `hybrid_rrf_rerank` (`lexical_cross_scorer`) | `0.5` | `100` | `true` | `0.7525` | `0.9921` | `1.0000` | `0.0000` | `3.108` | `3.927` | FAIL |

- **ADR-003 Verdict (`ENABLE_RERANKER` remains `false`):** Baseline `hybrid_rrf_default` `context_precision` is `0.9952` (threshold `< 0.75`); `hybrid_rrf_rerank` using deterministic `lexical_cross_scorer` (not a neural cross-encoder) measured `0.9921` (`-0.31%`, required `> +10.0%`) at `3.927 ms` p95 (limit `< 200 ms`).
- **54-case Layer 3 sweep** archived in [`artifacts/benchmarks/ragas_sweep.json`](./artifacts/benchmarks/ragas_sweep.json): `faithfulness=0.8833`, `context_precision=0.9952`, `context_recall=0.9886`, `abstention_accuracy=1.0000`, `retrieval_p50_ms=2.395`, `retrieval_p95_ms=3.219`, `passed=true` (`false_abstentions`: `sh-05`, `sh-13`).
- **Security & CI gates:** `backend/tests/evals/promptfooconfig.yaml` covers indirect prompt injection, delimiter breakouts (`</retrieved_context>`, `</CHUNK >`), system-prompt extraction, ACL bypass, and hallucinated citations; `backend/tests/evals/test_prompt_injection_redteam.py` verifies escaping, citation allowlisting, `OpenAICompatibleLLMAdapter` framing, live `acl_tenant` pre-filtering, and OTel canary suppression.

## Live Console (M4)

The Next.js 15 App Router console connects directly to the FastAPI backend with zero fabricated fallback metrics:

- **Query Playground (`/`):** Live category-filtered query composer (all 12 corpus categories), real-time SSE **Agent Step Timeline** (`step` → `answer` → `done`), Grounded/Abstained/Degraded semantic badges, Jaeger trace deep-links, clickable citation chips, and an expandable **Document Chunks Inspector** calling `GET /v1/documents/{document_id}/chunks`.
- **Eval Diff Console (`/evals`):** Reads `GET /v1/evals/summary` (backed by real files under `artifacts/benchmarks/`), comparing measured SLOs against target floors, offering an interactive baseline-vs-candidate ablation diff selector, honest ADR-003 reranker gate status (`ENABLE_RERANKER=false`), `pgvector` `halfvec(1536)` storage/planner summary, and per-category RAGAS breakdown.
- **Trace Waterfall Inspector (`/traces`):** Reads `GET /v1/traces/recent` (PII-safe Jaeger proxy allowlisting only OTel/GenAI/MCP/FastMCP and numeric/boolean/reason `kestrel.*` keys; strips arbitrary user tags and logs), with service filters (`All`, `kestrel-api`, `kestrel-mcp`), proportional span waterfalls, and offline fallback when Jaeger is unreachable.
- **Smoke Verification (`scripts/verify_m4_console.py`):** Run `make verify-m4-console` (after `npm run build` in `frontend/`) to verify `/v1/evals/summary`, live grounded/unanswerable SSE streaming, `/v1/documents/{id}/chunks`, PII-safe `/v1/traces/recent` canary suppression, and HTTP 200 SSR HTML + WCAG semantic landmarks across `/`, `/evals`, and `/traces`. (Uses HTTP/SSE + stdlib DOM landmark verification; Playwright browser binaries are not installed in this environment.)

## Milestone Status

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Repo governance, Docker Compose + observability, Python 3.12 skeleton + `0001_initial_schema`, Next.js 15 shell | Complete |
| M1 | Async ingestion, chunker, embeddings, hybrid RRF SQL query, verified query plans & storage metrics | Complete |
| M2 | LangGraph corrective RAG loop, FastMCP tools, end-to-end OTel GenAI spans | Complete |
| M3 | Golden dataset, ablations (`rrf` vs `rrf_rerank`), 4-layer GitHub Actions CI gate | Complete |
| M4 | Live Playground, citation chips, Eval Diff viewer, Trace Inspector, smoke check | Complete |
| M5 | Helm chart (`kind` parity) and Terraform module validation | Planned |

## License

Licensed under the [Apache License, Version 2.0](./LICENSE).
