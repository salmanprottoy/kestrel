# Kestrel

Apache-2.0 open-source, self-hostable **eval-first agentic RAG and Model Context Protocol (MCP) platform** built on PostgreSQL 17 (`pgvector`), Python 3.12, OpenTelemetry GenAI, and Next.js 15.

> **Status:** **v0.1.0 complete (Milestones M0–M5)** — non-root multi-stage Docker images, `kind`-verified Helm chart (rolling upgrade, HPA, PDB, optional `ServiceMonitor`, automatic Alembic migration `initContainer`), validated Terraform modules (`vpc`, `eks`, `rds_pgvector`, `iam_irsa`) for `dev` and `prod`, Next.js 15 console, FastMCP Streamable HTTP server, OTel GenAI tracing, and 4-layer CI gates. All five measured verification artifacts are archived under `artifacts/benchmarks/`.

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
├── infra/                    # Docker Compose, Helm chart (kestrel), Terraform modules/envs, OTel configs
├── scripts/                  # Seed, pgvector benchmark, ablation, trace & console verification scripts
├── artifacts/benchmarks/     # Archived measured evidence (M1–M5)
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
make docker-build       # build non-root kestrel-backend:local and kestrel-ui:local images
make helm-lint          # helm lint (default + kind values) and render check
make terraform-validate # terraform fmt -check and validate dev & prod environments
make kind-verify        # ephemeral kind cluster deploy, rolling upgrade, HTTP probes & cleanup
make backend-lint       # ruff check . && mypy src
make backend-test       # pytest -v (unit + pgvector integration tests)
make frontend-check     # eslint, tsc --noEmit, next build
make migrate            # alembic upgrade head
make down               # stop Docker Compose stack
```

### Kubernetes (`kind` + Helm) Quickstart

```bash
make docker-build
kind create cluster --name kestrel-verify
kind load docker-image kestrel-backend:local kestrel-ui:local --name kestrel-verify
# On Docker Desktop multi-platform stores, pre-load linux/arm64 or linux/amd64 pgvector image if needed, or let kind pull it:
helm install kestrel ./infra/helm/kestrel \
  -f ./infra/helm/kestrel/values-kind.yaml \
  --namespace kestrel --create-namespace --wait --timeout 240s

kubectl -n kestrel port-forward svc/kestrel-api 8000:8000 &
curl -sf http://127.0.0.1:8000/healthz
curl -sf http://127.0.0.1:8000/readyz
kind delete cluster --name kestrel-verify
```

### Terraform (AWS Reference Modules)

Validate formatting and configuration across `dev` and `prod` (no static AWS credentials required; modules enforce KMS encryption, private DB subnets, IMDSv2, SSL-only RDS PG17 with `manage_master_user_password = true`, and IRSA least-privilege roles):

```bash
make terraform-validate
```

### MCP Client Configuration

Kestrel exposes a FastMCP Streamable HTTP endpoint at `http://localhost:8001/mcp` (`kestrel_status`, `search_knowledge_base`, `inspect_document_chunks`, `ask_grounded_agent`). Point any MCP-compatible client at the URL:

```json
{
  "mcpServers": {
    "kestrel": {
      "url": "http://localhost:8001/mcp"
    }
  }
}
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

## Kubernetes & Infrastructure Verification (M5)

Archived in [`artifacts/benchmarks/m5_kind_verification.json`](./artifacts/benchmarks/m5_kind_verification.json) (`helm v4.3.3`, `kind v0.33.0`, `kubectl v1.38.0`, `terraform v1.5.7`, `Docker 29.10.1`):

- **Non-root container images:** `kestrel-backend:local` (`Config.User=10001:10001`, `556430380` bytes) and `kestrel-ui:local` (`Config.User=10001:10001`, `322403622` bytes).
- **Helm lint & live `kind` deploy (`kestrel-verify`, namespace `kestrel`):** `helm lint` passed on both default and `values-kind.yaml`; all 4 pods (`kestrel-api`, `kestrel-mcp`, `kestrel-postgres`, `kestrel-ui`) reached `1/1 Running` with `0` restarts, and the `migrate` init container completed with exit code `0`.
- **Zero-downtime rolling upgrade:** `helm upgrade kestrel ./infra/helm/kestrel -f ./infra/helm/kestrel/values-kind.yaml --namespace kestrel --set api.env.LOG_LEVEL=INFO --wait --timeout 180s` upgraded release to revision `2` (`deployed`), bringing new `kestrel-api` pod `1/1 Running` while the previous pod transitioned to `Terminating`.
- **Port-forward probes:** `GET /healthz` → `200` (`{"status":"ok","version":"0.1.0"}`), `GET /readyz` → `200` (`{"status":"ready","pgvector_version":"1.0.0"}`), `GET /metrics` → `200` (`3250` bytes, `54` lines, `has_kestrel_metrics=true`), UI `GET /` → `200` (`25167` bytes).
- **Terraform validation:** `terraform fmt -check -recursive infra/terraform` passed; `terraform init -backend=false && terraform validate` returned `Success! The configuration is valid.` in both `infra/terraform/environments/dev` and `infra/terraform/environments/prod`.
- **Cleanup:** Helm release uninstalled and ephemeral `kestrel-verify` `kind` cluster deleted.

## Archived Benchmark & Verification Summary (v0.1.0)

| Milestone | Artifact | Key Measured Result |
| --- | --- | --- |
| M1 | [`artifacts/benchmarks/pgvector_plan.json`](./artifacts/benchmarks/pgvector_plan.json) | Hybrid RRF p50 `2.407 ms`, p95 `3.122 ms` (`< 200 ms` SLO); `halfvec(1536)` HNSW index saved `49.92%` (`4808.0 KiB` → `2408.0 KiB`) |
| M2 | [`artifacts/benchmarks/m2_trace_proof.json`](./artifacts/benchmarks/m2_trace_proof.json) | Unified FastMCP (`debb6fd32d30e75bb1b3f76446ec24b8`) & FastAPI (`b83a34958509117d4b8debbf6ce0df8b`) traces; `pii_leak_count=0` across `22` traces |
| M3 | [`artifacts/benchmarks/ablation.json`](./artifacts/benchmarks/ablation.json) | `hybrid_rrf_default` passed (`faithfulness=0.8833`, `context_precision=0.9952`, `abstention=1.0000`, p95 `2.831 ms`); `ENABLE_RERANKER` stays `false` (`-0.31%` vs `> +10%` required) |
| M3 | [`artifacts/benchmarks/ragas_sweep.json`](./artifacts/benchmarks/ragas_sweep.json) | 54-case Layer 3 sweep passed (`faithfulness=0.8833`, `context_precision=0.9952`, `context_recall=0.9886`, `abstention_accuracy=1.0000`, p95 `3.219 ms`) |
| M5 | [`artifacts/benchmarks/m5_kind_verification.json`](./artifacts/benchmarks/m5_kind_verification.json) | Non-root images (`10001:10001`), Helm `kind` deploy + revision `2` rolling upgrade, HTTP `200` on `/healthz`, `/readyz` (`pgvector_version=1.0.0`), `/metrics`, UI `/`, Terraform `dev`/`prod` valid |

## Milestone Status

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Repo governance, Docker Compose + observability, Python 3.12 skeleton + `0001_initial_schema`, Next.js 15 shell | Complete |
| M1 | Async ingestion, chunker, embeddings, hybrid RRF SQL query, verified query plans & storage metrics | Complete |
| M2 | LangGraph corrective RAG loop, FastMCP tools, end-to-end OTel GenAI spans | Complete |
| M3 | Golden dataset, ablations (`rrf` vs `rrf_rerank`), 4-layer GitHub Actions CI gate | Complete |
| M4 | Live Playground, citation chips, Eval Diff viewer, Trace Inspector, smoke check | Complete |
| M5 | Non-root Dockerfiles, Helm chart (`kind` parity), Terraform modules (`dev`/`prod`), v0.1.0 release evidence | Complete |

## License

Licensed under the [Apache License, Version 2.0](./LICENSE).
