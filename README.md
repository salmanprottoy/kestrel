# Kestrel

[![PR Gate (4-Layer CI)](https://github.com/salmanprottoy/kestrel/actions/workflows/pr-gate.yml/badge.svg)](https://github.com/salmanprottoy/kestrel/actions/workflows/pr-gate.yml)
[![Nightly Eval & Red-Team](https://github.com/salmanprottoy/kestrel/actions/workflows/nightly-eval-redteam.yml/badge.svg)](https://github.com/salmanprottoy/kestrel/actions/workflows/nightly-eval-redteam.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL 17 + pgvector](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-336791?logo=postgresql&logoColor=white)

Kestrel is an Apache-2.0 open-source, self-hostable **eval-first agentic RAG and Model Context Protocol (MCP) platform**. It unifies document metadata, optional `JSONB` metadata filtering, `TSVECTOR` lexical search, and `HALFVEC(1536)` dense embeddings inside a single PostgreSQL 17 database—paired with a corrective LangGraph agent, FastMCP Streamable HTTP tooling, OpenTelemetry GenAI tracing, 4-layer CI evaluation gates, and a Next.js 15 console. Everything runs locally for €0.

## Key Features

- **Single-store hybrid RRF retrieval:** PostgreSQL 17 with `pgvector` `HALFVEC(1536)` HNSW cosine search, stored generated `TSVECTOR` GIN full-text search, `JSONB` `@>` metadata pre-filtering, and SQL Reciprocal Rank Fusion (`k=60`)—no separate vector database or dual-write drift.
- **Corrective LangGraph RAG & structured abstention:** Explicit `retrieve -> reformulate/rerank -> abstain/generate` workflow with bounded retries, untrusted `<retrieved_context>` boundary escaping, citation binding/allowlisting, and explicit `grounded=false` abstention instead of hallucination.
- **FastMCP Streamable HTTP & PII-safe OTel GenAI spans:** Dual-exposes retrieval and agent workflows over FastAPI (REST/SSE on `:8000`) and FastMCP Streamable HTTP (`:8001/mcp`) with `FASTMCP_TELEMETRY_MODE=native` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` enforced by default.
- **4-layer CI evaluation & security gates:** Deterministic unit/type/build checks (Layer 1), ephemeral `pgvector:pg17` migrations + 25-case PR eval gate + regression test + prompt-injection red-team checks (Layer 2), nightly 54-case sweep + Promptfoo config (Layer 3), and Terraform, Helm + `kubeconform`, Docker, and Trivy CVE scans (Layer 4).
- **Live Next.js 15 Eval & Trace Console:** Warm, minimal editorial UI with a live SSE Query Playground (`/`), interactive Ablation & Eval Diff Console (`/evals` backed by archived JSON), and PII-allowlisted Jaeger Trace Waterfall Inspector (`/traces`).
- **Cloud-ready IaC & local `kind` parity:** Non-root (`10001:10001`) multi-stage Docker images, `kind`-verified Helm chart (auto-migration `initContainer`, HPA, PDB, optional `ServiceMonitor`), and validated AWS Terraform modules (`vpc`, `eks`, `rds_pgvector`, `iam_irsa`).

**Status:** **v0.1.0 complete (Milestones M0–M5)** and passing all live GitHub Actions CI layers on `main` (Layer 1 unit/lint/build, Layer 2 `pgvector:pg17` integration + eval gate + red-team, Layer 4 Terraform + Helm/`kubeconform` + Docker/Trivy). All five measured verification artifacts are archived under [`artifacts/benchmarks/`](./artifacts/benchmarks/).

## Quickstart (€0 Local Stack)

### Prerequisites

- **Docker & Docker Compose v2**
- **Python 3.12** via [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** and `npm`
- Optional: **Helm 3.18+**, **Terraform >= 1.5**, and **[`kind`](https://kind.sigs.k8s.io/)** (for Kubernetes verification)

### 1. Configure hooks and start the local infrastructure stack

```bash
git clone https://github.com/salmanprottoy/kestrel.git
cd kestrel
git config core.hooksPath .githooks
cp .env.example .env
make up
docker compose -f infra/docker-compose.yml ps
```

### 2. Migrate PostgreSQL, seed 120 technical docs, and start the backend

```bash
# Export root .env variables so backend commands pick up configured OTLP/LLM settings
set -a && source .env && set +a
cd backend
uv sync --python 3.12
uv run alembic upgrade head
uv run python ../scripts/seed_corpus.py   # 120 docs / 600 chunks (idempotent)
uv run uvicorn kestrel.entrypoints.api_main:app --reload --port 8000
```

In another terminal, start the FastMCP Streamable HTTP server (optional, for MCP clients):

```bash
make run-mcp   # listens on http://localhost:8001/mcp
```

### 3. Try ingest, hybrid search, and grounded streaming queries

```bash
# Ingest a Markdown document (idempotent by content hash)
curl -sS -X POST http://localhost:8000/v1/ingest \
  -H 'Content-Type: application/json' \
  -d '{"source_uri":"docs/demo/hello.md","title":"Hello Kestrel","doc_type":"markdown","content":"# Storage\nKestrel stores vectors as halfvec(1536) in PostgreSQL 17."}'

# Hybrid semantic + lexical RRF search
curl -sS -X POST http://localhost:8000/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"pgvector halfvec","top_k":5}'

# Grounded corrective RAG query (JSON)
curl -sS -X POST http://localhost:8000/v1/query \
  -H 'Content-Type: application/json' \
  -d '{"question":"How does pgvector halfvec reduce HNSW index memory?","stream":false}'

# Grounded corrective RAG query (Server-Sent Events)
curl -N -sS -X POST http://localhost:8000/v1/query \
  -H 'Content-Type: application/json' \
  -d '{"question":"How does pgvector halfvec reduce HNSW index memory?","stream":true}'
```

### 4. Start the Next.js 15 console

```bash
cd frontend
npm install
npm run dev    # http://localhost:3000
```

### Local Service & Observability URLs

| Service | URL | Notes |
| --- | --- | --- |
| Console UI (Next.js 15) | `http://localhost:3000` | Playground (`/`), Eval Diff (`/evals`), Trace Waterfall (`/traces`) |
| Backend API (FastAPI) | `http://localhost:8000` | OpenAPI docs at `/docs`, probes at `/healthz` and `/readyz` |
| MCP Server (FastMCP) | `http://localhost:8001/mcp` | Streamable HTTP JSON-RPC endpoint |
| Jaeger UI | `http://localhost:16686` | Distributed traces |
| Prometheus | `http://localhost:9090` | Scraped `kestrel_*` metrics |
| Grafana | `http://localhost:3001` | Local dashboards (`admin` / `admin`; anonymous Viewer locally) |
| OTel Collector | `http://localhost:4317` (gRPC), `:4318` (HTTP), `:13133` (health) | `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` |

### MCP Client Configuration

Point any MCP-compatible IDE, CLI, or agent host at Kestrel's Streamable HTTP server:

```json
{
  "mcpServers": {
    "kestrel": {
      "url": "http://localhost:8001/mcp"
    }
  }
}
```

### Kubernetes (`kind` + Helm) & Terraform

```bash
# Build non-root images and verify on a local ephemeral kind cluster
make docker-build
kind create cluster --name kestrel-verify
kind load docker-image kestrel-backend:local kestrel-ui:local --name kestrel-verify
helm install kestrel ./infra/helm/kestrel \
  -f ./infra/helm/kestrel/values-kind.yaml \
  --namespace kestrel --create-namespace --wait --timeout 240s

kubectl -n kestrel port-forward svc/kestrel-api 8000:8000 &
curl -sf http://127.0.0.1:8000/healthz
curl -sf http://127.0.0.1:8000/readyz
kind delete cluster --name kestrel-verify

# Validate AWS Terraform modules (no static AWS keys needed)
make terraform-validate
```

## API & MCP Contracts

### HTTP API (`api_main.py`, `:8000`)

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/ingest` | Idempotent document ingestion (`sha256` hash dedup, structural chunking, batched embeddings) |
| `POST` | `/v1/search` | Hybrid semantic + lexical RRF search with `alpha`, `ef_search`, and `metadata_filter` |
| `POST` | `/v1/query` | Corrective LangGraph RAG agent returning `AgentRunResult` JSON or SSE (`step`, `answer`, `done`) |
| `GET` | `/v1/documents/{document_id}/chunks` | Ordered chunks stored for a document UUID |
| `GET` | `/v1/evals/summary` | Read-only summary of archived JSON artifacts under `artifacts/benchmarks/` |
| `GET` | `/v1/traces/recent` | PII-allowlisted proxy over Jaeger recent traces (`kestrel-api` / `kestrel-mcp`) |
| `GET` | `/metrics` | Prometheus exposition metrics (route-template path labels) |
| `GET` | `/healthz`, `/readyz` | Liveness and PostgreSQL/`pgvector` readiness probes |

### FastMCP Tools (`mcp_main.py`, `:8001/mcp`)

| Tool | Signature | Purpose |
| --- | --- | --- |
| `kestrel_status` | `() -> dict` | Service name, version, status, and milestone |
| `search_knowledge_base` | `(query, top_k=5, doc_type=None) -> dict` | Hybrid semantic + PostgreSQL full-text (`ts_rank_cd`) RRF search with optional metadata filter |
| `inspect_document_chunks` | `(document_id) -> dict` | Return ordered chunks for a document UUID |
| `ask_grounded_agent` | `(question, metadata_filter=None) -> dict` | Corrective LangGraph RAG returning answer, citations, abstention, and `trace_id` |

## Architecture

```text
Next.js 15 Console (:3000) ──► FastAPI HTTP/SSE (:8000) ──┐
                                                          ├──► Application Core (LangGraph Agent + Use Cases)
External MCP Host          ──► FastMCP HTTP (:8001/mcp) ──┘          │
                                                                     ▼
                                                 Pure Domain Ports (VectorStore, LLM, Reranker)
                                                                     │
                             ┌───────────────────────────────────────┴────────────────────────────┐
                             ▼                                       ▼                            ▼
             PostgreSQL 17 + pgvector (halfvec/GIN/RRF)   Swappable LLM / Ollama      Optional Reranker (ADR-003)
                             │
                             ▼ (OTLP gRPC :4317, message content suppressed)
                     OpenTelemetry Collector ──► Jaeger (:16686) & Prometheus (:9090) ──► Grafana (:3001)
```

Backend code under `backend/src/kestrel/` follows **Hexagonal Architecture**:
- `domain/` — pure Python/Pydantic entities and port protocols (import boundary enforced by `tests/unit/test_domain.py`).
- `application/` — `IngestService`, `HybridQueryService`, `AgentWorkflow`, and prompt/citation guardrails.
- `adapters/` — `chunker.py`, `llm_provider.py`, `postgres_hybrid.py`, `reranker.py`, `telemetry.py`, `eval_metrics.py`.
- `entrypoints/` — `api_main.py` and `mcp_main.py`.

Architecture decisions live in [`docs/adr/`](./docs/adr/) (`0001`–`0004`), the domain glossary in [`CONTEXT.md`](./CONTEXT.md), and the original v0.1.0 blueprint in [`plan.md`](./plan.md).

## Configuration

All runtime settings are read from environment variables (see [`.env.example`](./.env.example)):

| Variable | Default | Notes |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://kestrel:kestrel@localhost:5432/kestrel` | PostgreSQL 17 + `pgvector` DSN |
| `LLM_PROVIDER` | `deterministic` | `deterministic` (€0 offline), `openai_compatible`, or `ollama` |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible or Ollama endpoint |
| `LLM_API_KEY` | empty | Optional bearer token for remote providers |
| `EMBEDDING_MODEL` | `nomic-embed-text` | Embedding model name for remote/Ollama provider |
| `CHAT_MODEL` | `qwen2.5:7b` | Chat model name for remote/Ollama provider |
| `EMBEDDING_DIM` | `1536` | Vector dimension matching `HALFVEC(1536)` schema |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `8.0` / `3` | Retry budget with circuit breaker |
| `EF_SEARCH_DEFAULT` / `RRF_ALPHA_DEFAULT` | `100` / `0.5` | HNSW recall knob & dense/lexical RRF balance |
| `ENABLE_RERANKER` | `false` | Kept `false` unless earned via ablation (ADR-0003) |
| `AGENT_MAX_ATTEMPTS` | `2` | Maximum retrieval attempts before abstention |
| `AGENT_MIN_CANDIDATES` / `AGENT_MIN_MEAN_RRF` | `2` / `0.008` | Evidence floor triggering retry or abstention |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4317` | Empty disables OTLP export |
| `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` | `false` | Keeps raw prompts and document bodies out of spans |
| `FASTMCP_TELEMETRY_MODE` | `native` | Emits `gen_ai.operation.name="execute_tool"` spans |
| `JAEGER_QUERY_URL` | `http://localhost:16686` | Upstream for PII-allowlisted `/v1/traces/recent` proxy |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend URL used by the Next.js 15 console |

## Tests & Verification Commands

```bash
make backend-lint       # ruff check . && mypy src
make backend-test       # pytest -v (unit + pgvector integration + eval gate + red-team)
make frontend-check     # eslint, tsc --noEmit, next build
make seed               # idempotently seed 120 docs / 600 chunks
make benchmark-pgvector # EXPLAIN (ANALYZE, BUFFERS), latency & halfvec storage proof
make verify-m2-trace    # live FastMCP + FastAPI Jaeger traces & canary PII leak audit
make verify-m4-console  # live API/SSE/eval/trace proxy + SSR HTML landmark smoke check
make ablation           # 5-profile ADR-003 ablation -> artifacts/benchmarks/ablation.json
make eval-gate          # 25-case Layer 2 PR gate + degradation regression test
make ragas-sweep        # 54-case Layer 3 sweep -> artifacts/benchmarks/ragas_sweep.json
make redteam            # prompt-injection, delimiter breakout, ACL & PII tests
make docker-build       # build non-root kestrel-backend:local & kestrel-ui:local
make helm-lint          # helm lint (default + values-kind.yaml) & template render check
make terraform-validate # terraform fmt -check & validate (dev + prod)
make kind-verify        # ephemeral kind cluster deploy, rolling upgrade, probes & cleanup
```

## Measured Benchmarks & Verification (v0.1.0)

Every published metric is measured and archived under [`artifacts/benchmarks/`](./artifacts/benchmarks/):

| Milestone | Artifact | Key Measured Result |
| --- | --- | --- |
| M1 | [`pgvector_plan.json`](./artifacts/benchmarks/pgvector_plan.json) | Warm hybrid RRF `p50=2.407 ms`, **`p95=3.122 ms`** (`< 200 ms` SLO); 10,200-row default-planner proof selects HNSW + FTS GIN with **0 `Seq Scan`** (`0.652 ms`); `halfvec(1536)` vs `vector(1536)` saved **49.92%** HNSW index (`4808.0 -> 2408.0 KiB`), **48.87%** table incl. TOAST, **49.22%** total relation |
| M2 | [`m2_trace_proof.json`](./artifacts/benchmarks/m2_trace_proof.json) | Unified FastMCP (`debb6fd32d30e75bb1b3f76446ec24b8`) & FastAPI (`b83a34958509117d4b8debbf6ce0df8b`) Jaeger traces; `22` traces audited with **`pii_leak_count=0`** |
| M3 | [`ablation.json`](./artifacts/benchmarks/ablation.json) | 54-case ablation: `hybrid_rrf_default` passed (`faith=0.8833`, `prec=0.9952`, `rec=0.9886`, `abst=1.0000`, `p95=2.831 ms`); `ENABLE_RERANKER` stays `false` (`lexical_cross_scorer` gain `-0.31%` vs `> +10%` required) |
| M3 | [`ragas_sweep.json`](./artifacts/benchmarks/ragas_sweep.json) | 54-case Layer 3 sweep passed (`faith=0.8833`, `prec=0.9952`, `rec=0.9886`, `abst=1.0000`, `p95=3.219 ms`) |
| M5 | [`m5_kind_verification.json`](./artifacts/benchmarks/m5_kind_verification.json) | Non-root images (`10001:10001`), Helm `kind` deploy (4/4 pods `1/1 Running`, `migrate` exit `0`), revision `2` rolling upgrade, HTTP `200` on `/healthz`, `/readyz` (`pgvector_version=1.0.0`), `/metrics`, UI `/`, Terraform `dev`/`prod` valid |

### Ablation Comparison (54 Golden Cases)

| Profile | `alpha` | `ef_search` | Reranker | Faithfulness | Context Precision | Context Recall | Abstention Acc. | p50 (ms) | p95 (ms) | Gate |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `dense_only` | `1.0` | `100` | `false` | `0.7395` | `0.9921` | `0.9886` | `0.0000` | `2.513` | `3.153` | FAIL |
| `hybrid_rrf_default` | `0.5` | `100` | `false` | `0.8833` | `0.9952` | `0.9886` | `1.0000` | `2.235` | `2.831` | PASS |
| `hybrid_rrf_ef40` | `0.5` | `40` | `false` | `0.8833` | `0.9952` | `0.9886` | `1.0000` | `2.185` | `3.071` | PASS |
| `hybrid_rrf_alpha70` | `0.7` | `100` | `false` | `0.7414` | `0.9952` | `0.9886` | `0.0000` | `2.313` | `3.174` | FAIL |
| `hybrid_rrf_rerank` (`lexical_cross_scorer`) | `0.5` | `100` | `true` | `0.7525` | `0.9921` | `1.0000` | `0.0000` | `3.108` | `3.927` | FAIL |

## Known Limits (v0.1.0)

- **Deterministic €0 defaults:** Out of the box, embeddings and evaluation scoring use deterministic offline implementations (`LLM_PROVIDER=deterministic`, `judge_mode="deterministic"`) so contributors and forks can run the entire stack and CI without API keys. Configure `LLM_PROVIDER=ollama` or `openai_compatible` for live generation/embeddings; `backend/tests/evals/test_deepeval_gate.py` and `run_ragas_sweep.py` default to deterministic scoring and include optional `EVAL_MODE=deepeval`/`ragas` paths when live judge packages and API keys are provided.
- **Offline reranker ablation:** The archived `hybrid_rrf_rerank` run used a deterministic lexical overlap scorer (`lexical_cross_scorer`), not neural cross-encoder weights (`sentence-transformers` is optional when `ENABLE_RERANKER=true`).
- **No built-in API auth, document authorization, or rate limiting:** `metadata_filter` is optional and caller-supplied, and `/v1/documents/{document_id}/chunks` reads by UUID without a principal check. Before exposing Kestrel to multiple permission scopes, enforce identity-bound document authorization on every exposed read path (REST and MCP)—an authentication-only gateway is insufficient unless all admitted callers may read the entire corpus.
- **Local Grafana access:** Local Docker Compose enables anonymous Viewer access with `admin`/`admin` for frictionless local debugging; tighten auth before shared deployments.
- **Console smoke verification:** `scripts/verify_m4_console.py` validates live HTTP/SSE, `/v1/evals/summary`, PII-safe `/v1/traces/recent`, and SSR HTML/WCAG landmarks; Chromium Playwright browser tests are not bundled yet.
- **Terraform not live-applied on AWS:** `infra/terraform/` passes `terraform fmt -check` and `terraform validate` (locally and in CI), and `infra/helm/kestrel` is verified on local `kind`, but live EKS/RDS provisioning has not been executed against an AWS account.

## Project Structure

```text
kestrel/
├── .github/                  # Issue/PR templates and 4-layer CI workflows
├── .githooks/commit-msg      # Conventional Commits & sole-author hook
├── artifacts/benchmarks/     # Archived measured evidence (M1–M5)
├── backend/                  # uv-managed Python 3.12 FastAPI + FastMCP + LangGraph + Alembic
│   ├── alembic/              # Reversible pgvector migrations (0001_initial_schema)
│   ├── src/kestrel/          # domain/, application/, adapters/, entrypoints/
│   └── tests/                # unit/, integration/, evals/ (golden dataset + red-team)
├── docs/adr/                 # Standalone Architecture Decision Records (0001–0004)
├── frontend/                 # Next.js 15 App Router + TypeScript + Tailwind console
├── infra/                    # Docker Compose, OTel configs, Helm chart, Terraform modules/envs
├── scripts/                  # Seed, pgvector benchmark, ablation, M2 trace & M4 console scripts
├── AGENTS.md                 # Guidance for coding agents
├── CONTEXT.md                # Pure domain glossary
├── CONTRIBUTING.md           # Contributor workflow, test layers & ADR template
├── CODE_OF_CONDUCT.md        # Contributor Covenant v2.1
├── LICENSE                   # Apache License 2.0
├── Makefile                  # Development, evaluation, and infra shortcuts
├── SECURITY.md               # Disclosure, PII telemetry & prompt-injection policies
└── plan.md                   # Original v0.1.0 architecture blueprint
```

## Contributing & Community

Contributions, bug reports, benchmarks, and feature ideas are welcome!

- Read [`CONTRIBUTING.md`](./CONTRIBUTING.md) for local setup, verification layers, and PR guidelines.
- Report a bug via [Bug report](https://github.com/salmanprottoy/kestrel/issues/new?template=bug_report.yml) or propose an improvement via [Feature request](https://github.com/salmanprottoy/kestrel/issues/new?template=feature_request.yml).
- Follow our [`CODE_OF_CONDUCT.md`](./CODE_OF_CONDUCT.md).
- Report security issues, prompt-injection bypasses, or PII telemetry leaks privately via [`SECURITY.md`](./SECURITY.md) or [GitHub Security Advisories](https://github.com/salmanprottoy/kestrel/security/advisories/new).
- Explore the domain model in [`CONTEXT.md`](./CONTEXT.md) and architecture decisions in [`docs/adr/`](./docs/adr/).

## License

Licensed under the [Apache License, Version 2.0](./LICENSE).
