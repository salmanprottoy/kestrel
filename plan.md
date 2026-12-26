# Kestrel (`kestrel`): Eval-First Agentic RAG & MCP Platform on PostgreSQL + Kubernetes

> **License:** Apache-2.0 | **Status:** Architecture & v0.1.0 Implementation Blueprint  
> **Core Stack:** Python 3.12 (`FastAPI`, `FastMCP`, `LangGraph`, `asyncpg`), PostgreSQL 17 (`pgvector` `halfvec` + GIN + RRF), Next.js 15 / TypeScript, OpenTelemetry GenAI, DeepEval + RAGAS + Promptfoo, Terraform, Kubernetes + Helm, GitHub Actions

---

## 1. Overview, Problem Statement & Open-Source Vision

**Kestrel** is an Apache-2.0 open-source, self-hostable **evaluation-first agentic RAG and Model Context Protocol (MCP) platform**. It is built for engineering teams and open-source maintainers who want to deploy grounded AI search and agent tooling over technical documentation without stitching together separate vector databases, proprietary observability SaaS, or brittle unmeasured prompts.

### Why Kestrel Exists
Most open-source RAG starters break down in production for four predictable reasons:
1. **Dual-write drift:** Splitting document metadata in PostgreSQL and vectors in an external store causes stale ACLs, orphaned chunks, and extra stateful operational overhead.
2. **Silent prompt & chunk regressions:** Without automated CI evaluation gates, changing a chunk splitter, top-k parameter, or system prompt degrades answer faithfulness undetected.
3. **Opaque agent tooling:** Tool-calling endpoints lack standard MCP transport (`Streamable HTTP`) and standardized OpenTelemetry GenAI spans across HTTP/JSON-RPC boundaries.
4. **Unverified re-ranking overhead:** Cross-encoders get enabled unconditionally even when retrieval metrics do not justify the extra 50–150ms latency tax.

### Design Principles & Non-Goals
- **PostgreSQL as the single transactional retrieval engine:** Unified storage for documents, `JSONB` metadata ACLs, `TSVECTOR` lexical search, `HALFVEC(1536)` dense embeddings, and SQL Reciprocal Rank Fusion (RRF).
- **Eval-first by default:** Every retrieval/prompt modification passes deterministic + `DeepEval` PR checks (`Faithfulness >= 0.85`, `Context Precision >= 0.80`) before merge.
- **Explicit Non-Goals:** Kestrel is not a general-purpose no-code chatbot builder or multi-modal video/audio pipeline; v0.1.0 targets high-precision text/Markdown/PDF knowledge bases, MCP interoperability, and Kubernetes-native operations.

---

## 2. System Architecture

The backend follows **Hexagonal Architecture (Ports & Adapters)** so core retrieval, corrective loop, and citation policies stay cleanly decoupled from FastAPI HTTP transport, FastMCP Streamable HTTP transport, LLM providers, and PostgreSQL SQL queries.

### Container & Dependency Diagram (C4 Level 2)

```mermaid
flowchart LR
    User["User / Maintainer (Next.js 15 Console)"] -->|HTTPS / SSE| API["FastAPI Adapter (HTTP & SSE)"]
    AgentClient["External MCP Host (IDE / CLI / Agent)"] -->|"Streamable HTTP + JSON-RPC (_meta traceparent)"| MCP["FastMCP Server Adapter"]

    subgraph HexCore["Hexagonal Application Core (Pure Python Ports)"]
        UseCases["Use Cases: Ingest, HybridQuery, AgentRun, EvalRun"]
        Graph["LangGraph Corrective RAG Agent"]
        Ports["Domain Ports: VectorStorePort, LLMPort, RerankerPort, EvalPort"]
        UseCases --> Graph
        Graph --> Ports
    end

    API --> UseCases
    MCP --> UseCases

    subgraph Adapters["Infrastructure Adapters"]
        PGAdapter["AsyncPG Hybrid Adapter (pgvector halfvec + GIN RRF)"]
        LLMAdapter["LiteLLM / OpenAI-Compatible Provider Adapter"]
        RerankAdapter["Optional Cross-Encoder Adapter (Earned Gate)"]
        EvalAdapter["DeepEval & RAGAS Runner"]
    end

    Ports --> PGAdapter
    Ports --> LLMAdapter
    Ports --> RerankAdapter
    UseCases --> EvalAdapter

    PGAdapter -->|"TCP 5432 / PgBouncer"| DB[("PostgreSQL 17 + pgvector")]
    API -.->|OTLP| OTel["OpenTelemetry Collector"]
    MCP -.->|"OTLP GenAI Spans"| OTel
    OTel --> Prom["Prometheus + Grafana"]
    OTel --> Jaeger["Jaeger / Tempo Traces"]
```

### Agentic Corrective RAG & MCP Request Flow

```mermaid
sequenceDiagram
    autonumber
    participant C as "Client / Next.js / MCP Host"
    participant S as "FastAPI or FastMCP"
    participant G as "LangGraph Agent"
    participant P as "PostgreSQL (halfvec + GIN)"
    participant R as "Cross-Encoder (Optional)"
    participant L as "LLM Generator"

    C->>S: "Query + Metadata Filter + W3C traceparent"
    S->>G: "Invoke AgentRun(query, filters)"
    G->>P: "SET LOCAL hnsw.ef_search=100; Hybrid RRF CTE (k=60)"
    P-->>G: "Top-20 fused candidates + chunk metadata"
    alt "Candidates < 3 or low mean RRF rank AND attempts < 2"
        G->>L: "Reformulate query (attempt + 1)"
        L-->>G: "Reformulated query"
        G->>P: "Retry Hybrid RRF CTE"
        P-->>G: "Refreshed candidates"
    end
    opt "Precision gate enabled (earned via ablation)"
        G->>R: "Rerank Top-20 -> Top-5 (score threshold > -5.0)"
        R-->>G: "Filtered Top-5 chunks"
    end
    alt "Zero chunks above confidence floor"
        G-->>S: "Structured Abstention (insufficient evidence)"
    else "Grounded context available"
        G->>L: "Generate Pydantic-cited response"
        L-->>G: "Answer + exact chunk citations + token usage"
        G-->>S: "Streamed answer + trace_id"
    end
    S-->>C: "Response + GenAI trace metadata"
```

---

## 3. Architecture Decision Records (ADRs)

### ADR-001: Single PostgreSQL (`pgvector halfvec` + GIN + RRF) vs. Separate Vector Database
- **Status:** Accepted
- **Context:** Running PostgreSQL for metadata alongside a dedicated vector database creates synchronization bugs, eventual consistency during document deletion, and extra stateful workloads to back up and scale in Kubernetes.
- **Options Considered:**
  1. Separate Qdrant or Chroma cluster synced asynchronously from PostgreSQL.
  2. Unified PostgreSQL 17 using `HALFVEC(1536)` + HNSW + `TSVECTOR` GIN + SQL Reciprocal Rank Fusion (RRF).
- **Decision:** Standardize on unified PostgreSQL 17 (`halfvec` + GIN + RRF CTE).
- **Consequences / Trade-offs:**
  - *Gained:* ACID consistency on document updates/deletes, 50% RAM savings on vector indexes via `halfvec` (2 bytes/dim vs 4 bytes/dim), zero cross-network sync lag, and exact `JSONB` pre-filtering in one query.
  - *Given up:* Beyond ~10M–50M chunks per single table, vertical memory limits require table partitioning (`pg_partman`) or dedicated sharded vector storage.

### ADR-002: FastMCP Streamable HTTP vs. REST-Only Tool Endpoints
- **Status:** Accepted
- **Context:** Open-source agent clients and coding IDEs integrate natively via MCP, requiring distributed tracing across JSON-RPC calls as well as standard HTTP UI endpoints.
- **Options Considered:**
  1. Expose REST endpoints only and maintain separate client SDK wrappers.
  2. Dual-expose application use cases through FastAPI (web UI & batch ingestion) and **FastMCP Streamable HTTP** (external agents) with native OpenTelemetry GenAI semantic conventions.
- **Decision:** Expose core tools (`search_knowledge_base`, `inspect_document_chunks`, `ask_grounded_agent`) via FastMCP Streamable HTTP (`FASTMCP_TELEMETRY_MODE=native`).
- **Consequences / Trade-offs:**
  - *Gained:* Standards-compliant MCP interoperability plus automatic `gen_ai.operation.name="execute_tool"` spans and W3C context propagation across HTTP headers and JSON-RPC `params._meta`.
  - *Given up:* Requires strict Pydantic schema discipline shared across both FastAPI and MCP adapters.

### ADR-003: Earned Cross-Encoder Re-Ranking vs. Always-On Re-Ranking
- **Status:** Accepted
- **Context:** Cross-encoders (`ms-marco-MiniLM-L-6-v2`) boost precision on ambiguous corpora at the cost of 50–150ms CPU latency per query.
- **Options Considered:**
  1. Run a cross-encoder unconditionally on all retrieval queries.
  2. Keep re-ranking behind `ENABLE_RERANKER`, enabling it only when baseline golden-set `context_precision < 0.75` and an ablation proves `> 10%` precision improvement within the `< 200ms` retrieval p95 SLO.
- **Decision:** Gate cross-encoder re-ranking behind reproducible ablation thresholds.
- **Consequences / Trade-offs:**
  - *Gained:* No wasted CPU/latency on corpora where HNSW+BM25 RRF already exceeds precision targets.
  - *Given up:* Requires maintaining two reproducible CI benchmark profiles (`rrf` vs `rrf_rerank`).

### ADR-004: 4-Layer CI Regression Gates vs. Running Full LLM-as-a-Judge on Every Commit
- **Status:** Accepted
- **Context:** Running large LLM-as-a-judge evaluation suites on every push makes contributor PRs slow, costly, and flaky if floating model aliases change upstream.
- **Options Considered:**
  1. Execute full RAGAS synthetic + golden sweeps on every commit.
  2. Partition CI into Layer 1 (deterministic unit/SQL `<15s`), Layer 2 (25-case curated `DeepEval` PR gate with a pinned judge version), Layer 3 (nightly/manual full `RAGAS` + `Promptfoo` red-team), and Layer 4 (container/Helm/Trivy checks).
- **Decision:** Adopt the 4-layer gate architecture with pinned judge models and deterministic fallback fixtures for offline forks.
- **Consequences / Trade-offs:**
  - *Gained:* Fast PR turnaround, predictable CI API spend, zero judge-alias drift, and automated regression blocking.
  - *Given up:* Long-tail benchmark sweeps run nightly rather than synchronously on every commit.

---

## 4. Tech Stack & Local-First (€0) Development Strategy

| Layer | Production Stack | Why Chosen | Free Local macOS Equivalent (€0) |
|---|---|---|---|
| **Backend API** | Python 3.12, FastAPI, Pydantic v2, Uvicorn | Async I/O, typed schemas, OpenAPI 3.1 | Identical via `uv` / Docker Compose |
| **MCP Server** | `fastmcp` (Streamable HTTP) | Native OTel GenAI spans + W3C `_meta` propagation | Identical on `localhost:8001/mcp` |
| **Agent Orchestrator** | `langgraph` | Explicit state machine, bounded retry edges, inspectable nodes | Identical locally |
| **Database & Search** | PostgreSQL 17 + `pgvector` (`halfvec`, HNSW, GIN) | Single ACID store for chunks, FTS, metadata, vectors | `pgvector/pgvector:pg17` container |
| **Embeddings & LLM** | OpenAI-compatible endpoint via `LLMPort` | Swappable model routing with retries & circuit breaker | Local **Ollama** (`nomic-embed-text` / `qwen2.5`) or deterministic CI mock |
| **Eval & Red-Team** | `deepeval`, `ragas`, `promptfoo` | Pytest-native PR gating + RAG metrics + injection testing | Runs locally & in GitHub Actions |
| **Observability** | OpenTelemetry Collector, Prometheus, Jaeger/Tempo, Grafana | Vendor-neutral GenAI spans + burn-rate alerting | Full OTel + Jaeger + Prometheus stack in `docker-compose.yml` |
| **Web Console** | Next.js 15 (App Router), TypeScript, Tailwind CSS | Trace timeline + side-by-side eval diff viewer | Runs locally on `localhost:3000` |
| **Infra & K8s** | Terraform (`infra/terraform/`) + Helm (`infra/helm/kestrel/`) | Reproducible cluster/RDS provisioning + zero-downtime rollouts | **`kind`** (Kubernetes in Docker) + `terraform validate` |

---

## 5. Target Repository & Directory Layout

```text
kestrel/
├── LICENSE                         # Apache-2.0
├── CONTRIBUTING.md                 # Local dev setup, PR eval rules, ADR template
├── SECURITY.md                     # Coordinated disclosure & PII telemetry policy
├── .github/workflows/
│   ├── pr-gate.yml                 # Layer 1 unit/SQL + Layer 2 DeepEval PR gate + Helm/TF lint
│   └── nightly-eval-redteam.yml    # Layer 3 full RAGAS sweep + Promptfoo injection suite
├── backend/
│   ├── pyproject.toml              # uv-managed deps (fastapi, fastmcp, langgraph, asyncpg, deepeval)
│   ├── alembic/                    # Reversible SQL migrations (expand-contract + CONCURRENTLY)
│   ├── src/
│   │   ├── domain/                 # Pure entities, citation models, abstention rules, port ABCs
│   │   ├── application/            # IngestService, HybridQueryService, AgentWorkflow (LangGraph)
│   │   ├── adapters/
│   │   │   ├── postgres_hybrid.py  # asyncpg pool, halfvec RRF CTE, dynamic hnsw.ef_search
│   │   │   ├── llm_provider.py     # OpenAI-compatible / Ollama adapter + retry/circuit breaker
│   │   │   ├── reranker.py         # Conditional cross-encoder wrapper + score threshold
│   │   │   ├── chunker.py          # MarkdownHeaderTextSplitter + RecursiveCharacterTextSplitter
│   │   │   └── telemetry.py        # OTel tracer setup, PII suppression, Prometheus counters
│   │   └── entrypoints/
│   │       ├── api_main.py         # FastAPI REST/SSE app (/v1/query, /v1/ingest, /healthz, /readyz)
│   │       └── mcp_main.py         # FastMCP Streamable HTTP server (execute_tool spans)
│   └── tests/
│       ├── unit/                   # Domain, chunker boundaries, RRF math, abstention tests
│       ├── integration/            # pgvector EXPLAIN ANALYZE + RRF query integration tests
│       └── evals/
│           ├── golden_dataset.json # Curated 50+ cases (happy path, multi-hop, unanswerable)
│           ├── test_deepeval_gate.py
│           ├── run_ragas_sweep.py
│           └── promptfooconfig.yaml
├── frontend/                       # Next.js 15 + TypeScript trace & eval diff console
│   ├── src/app/
│   │   ├── page.tsx                # Live Query Playground (Citations, Latency, Cost, Abstention badge)
│   │   ├── evals/page.tsx          # Run-over-run Eval Diff Table (Precision, Recall, Faithfulness)
│   │   └── traces/page.tsx         # Retrieval + Agent step breakdown with OTel trace_id link
├── infra/
│   ├── docker-compose.yml          # Local Postgres+pgvector, OTel Collector, Jaeger, Prometheus, Grafana
│   ├── helm/kestrel/               # Chart.yaml, values.yaml, values-kind.yaml, Deployment, HPA, PDB, ServiceMonitor
│   └── terraform/                  # modules/{vpc,eks,rds_pgvector,iam_irsa}, environments/{dev,prod}
├── scripts/
│   ├── seed_corpus.py              # Reproducible public tech-docs corpus loader
│   └── run_ablation.py             # Ablates chunk_size, alpha, ef_search, and reranker on/off
└── README.md
```

---

## 6. Core Technical Contracts

### 6.1 PostgreSQL Schema (`halfvec` + HNSW + GIN + Metadata)

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_uri      TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    doc_type        TEXT NOT NULL CHECK (doc_type IN ('markdown', 'structured_pdf', 'prose')),
    content_hash    TEXT NOT NULL,
    metadata        JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE document_chunks (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index     INTEGER NOT NULL,
    content         TEXT NOT NULL,
    token_count     INTEGER NOT NULL CHECK (token_count > 0),
    search_vector   TSVECTOR GENERATED ALWAYS AS (
                        setweight(to_tsvector('english', coalesce(metadata->>'h1', '')), 'A') ||
                        setweight(to_tsvector('english', content), 'B')
                    ) STORED,
    embedding       HALFVEC(1536) NOT NULL,
    metadata        JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX CONCURRENTLY idx_chunks_doc_id ON document_chunks (document_id);
CREATE INDEX CONCURRENTLY idx_chunks_metadata_gin ON document_chunks USING gin (metadata);
CREATE INDEX CONCURRENTLY idx_chunks_fts_gin ON document_chunks USING gin (search_vector);
CREATE INDEX CONCURRENTLY idx_chunks_embedding_hnsw
    ON document_chunks USING hnsw (embedding halfvec_cosine_ops)
    WITH (m = 16, ef_construction = 64);
```

### 6.2 Single-Query Hybrid RRF Search SQL

```sql
SET LOCAL hnsw.ef_search = 100;

WITH semantic AS (
    SELECT
        id, document_id, content, metadata,
        1 - (embedding <=> CAST(:embedding AS halfvec(1536))) AS semantic_score,
        ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:embedding AS halfvec(1536)) ASC) AS rank
    FROM document_chunks
    WHERE (:has_filter = false OR metadata @> CAST(:filter_json AS jsonb))
    ORDER BY embedding <=> CAST(:embedding AS halfvec(1536)) ASC
    LIMIT :candidate_k
),
lexical AS (
    SELECT
        id, document_id, content, metadata,
        ts_rank_cd(search_vector, plainto_tsquery('english', :query)) AS lexical_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(search_vector, plainto_tsquery('english', :query)) DESC
        ) AS rank
    FROM document_chunks
    WHERE search_vector @@ plainto_tsquery('english', :query)
      AND (:has_filter = false OR metadata @> CAST(:filter_json AS jsonb))
    ORDER BY lexical_score DESC
    LIMIT :candidate_k
),
fused AS (
    SELECT
        COALESCE(s.id, k.id) AS chunk_id,
        COALESCE(s.document_id, k.document_id) AS document_id,
        COALESCE(s.content, k.content) AS content,
        COALESCE(s.metadata, k.metadata) AS metadata,
        (
            CAST(:alpha AS float) * COALESCE(1.0 / (60 + s.rank), 0.0) +
            (1.0 - CAST(:alpha AS float)) * COALESCE(1.0 / (60 + k.rank), 0.0)
        ) AS rrf_score
    FROM semantic s
    FULL OUTER JOIN lexical k ON s.id = k.id
)
SELECT chunk_id, document_id, content, metadata, rrf_score
FROM fused
ORDER BY rrf_score DESC
LIMIT :top_k;
```

### 6.3 FastMCP Tool Contracts (`entrypoints/mcp_main.py`)

```python
@mcp.tool()
async def search_knowledge_base(
    query: str,
    top_k: int = 5,
    doc_type: str | None = None,
) -> dict:
    """Run hybrid semantic+BM25 RRF search over indexed technical docs with citations."""
    ...

@mcp.tool()
async def ask_grounded_agent(
    question: str,
    metadata_filter: dict | None = None,
) -> dict:
    """Execute corrective LangGraph RAG loop returning answer, chunk citations, and abstention status."""
    ...
```

---

## 7. Reliability, Observability, SLOs & Security

### OpenTelemetry & GenAI Instrumentation
- `FASTMCP_TELEMETRY_MODE=native`: emits `tools/call {name}` spans with `gen_ai.operation.name="execute_tool"`, `gen_ai.tool.name`, and propagates W3C `traceparent` across HTTP headers and JSON-RPC `params._meta`.
- **PII Guardrail:** Raw prompts and document bodies are **excluded by default** from telemetry exports (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false`); only token counts, chunk IDs, latency, RRF scores, and status codes are emitted.

### Service-Level Objectives (SLOs)

```yaml
service: kestrel-rag-mcp
slos:
  - name: query-availability
    sli: count(status < 500) / count(total_queries)
    target: 99.9%
    window: 30d
    burn_rate_alerts:
      - severity: critical
        short_window: 5m
        long_window: 1h
        factor: 14.4
  - name: hybrid-retrieval-latency
    sli: histogram_quantile(0.95, retrieval_duration_seconds)
    target: "< 200ms"
  - name: eval-quality-floor
    sli: "DeepEval PR gate & nightly RAGAS"
    target: "Faithfulness >= 0.85, Context Precision >= 0.80, Context Recall >= 0.75"
```

### Failure-Mode Matrix ("What Happens When X Fails?")

| Failure Scenario | Built-in System Behavior |
|---|---|
| Upstream LLM API timeout / 429 rate-limit | Tenacity exponential backoff (max 3 retries, 8s timeout budget) -> circuit breaker opens -> falls back to secondary configured model or returns cited retrieved excerpts with `degraded=true`. |
| Unanswerable / off-corpus question | LangGraph retries query reformulation once; if fewer than 2 chunks clear minimum RRF floor, returns explicit structured abstention (`grounded=false`) rather than hallucinating. |
| Prompt injection inside ingested markdown/PDF | Chunks treated strictly as untrusted data inside `<retrieved_context>` tags; verified weekly by `Promptfoo` injection suite in Layer 3 CI. |
| PostgreSQL connection saturation | `asyncpg` bounded pool + PgBouncer transaction pooling; `GET /readyz` fails cleanly so K8s stops routing traffic while preserving `/healthz`. |

---

## 8. Infrastructure as Code (Terraform + Helm) & CI

### Terraform (`infra/terraform/`)
- `modules/vpc`: Isolated private subnets for cluster worker nodes and RDS, public subnets strictly for ALB/NAT.
- `modules/rds_pgvector`: RDS PostgreSQL 17 with parameter group enabling `pgvector`, encrypted storage, automated backups, and security group allowing port 5432 strictly from worker nodes.
- `modules/eks`: Kubernetes cluster with **OIDC provider enabled** and Pod Identity / IRSA role for backend pods (zero static cloud keys).

### Helm (`infra/helm/kestrel/`)
- Deployments for `kestrel-api` (FastAPI), `kestrel-mcp` (FastMCP), and `kestrel-ui` (Next.js).
- Liveness probe (`/healthz`), readiness probe (`/readyz` checking Postgres connectivity), non-root `securityContext`, resource requests/limits, `HorizontalPodAutoscaler` (`minReplicas: 2`), `PodDisruptionBudget` (`minAvailable: 1`), and `ServiceMonitor` scraping `/metrics`.
- `values-kind.yaml` provides 1-command parity testing on a local `kind` cluster.

### GitHub Actions (`.github/workflows/pr-gate.yml`)
1. `ruff` + `mypy` + `pytest tests/unit/` + Next.js `tsc --noEmit && npm run lint`.
2. Ephemeral `pgvector/pgvector:pg17` service container -> Alembic migrations + `EXPLAIN ANALYZE` HNSW index check + RRF SQL integration suite.
3. Run `deepeval test run tests/evals/test_deepeval_gate.py` against a pinned judge model version on the curated 25-case PR subset (fails build if `Faithfulness < 0.85`).
4. Validate Infra: `terraform fmt -check && terraform validate` + `helm lint infra/helm/kestrel` + `kubeconform` + `trivy` container image scan.

---

## 9. Step-by-Step Implementation Roadmap (Milestones M0–M5)

- **Milestone M0 — Repo Bootstrap & Local Compose (Days 1–2):**
  - Initialize `uv` Python project, `next` frontend, Apache-2.0 `LICENSE`, and `docker-compose.yml` (`pgvector:pg17`, OTel Collector, Jaeger, Prometheus, Grafana).
  - *Verify:* `docker compose up -d && docker compose ps` healthy; Alembic migration creates `documents` and `document_chunks` with `HALFVEC(1536)`.
- **Milestone M1 — Async Ingestion & Hybrid RRF Retrieval (Days 3–5):**
  - Implement structural/semantic chunker, async batch embedding upserts, and the RRF CTE query in `postgres_hybrid.py`.
  - *Verify:* Seed 100+ public markdown docs (`scripts/seed_corpus.py`), run `EXPLAIN ANALYZE` confirming HNSW + GIN index scans (zero sequential scans), and pass SQL integration tests.
- **Milestone M2 — LangGraph Agent + FastMCP Server + OTel (Days 6–9):**
  - Build `AgentWorkflow` (retry + abstention + citations), FastAPI streaming endpoint, and FastMCP Streamable HTTP server with `FASTMCP_TELEMETRY_MODE=native`.
  - *Verify:* Invoke `ask_grounded_agent` from an MCP client/inspector; inspect distributed trace in Jaeger across HTTP/MCP -> LangGraph -> Postgres without raw prompt leakage.
- **Milestone M3 — Golden Dataset, Ablations & 4-Layer CI Gate (Days 10–12):**
  - Curate 50+ golden cases (`golden_dataset.json`), run `scripts/run_ablation.py` (dense vs RRF vs RRF+CrossEncoder), and wire `.github/workflows/pr-gate.yml`.
  - *Verify:* Intentionally regress chunk size on a test PR and confirm CI fails automatically at the DeepEval gate.
- **Milestone M4 — Next.js Eval & Trace Console (Days 13–15):**
  - Build Next.js console displaying live grounded answers, citation chips, OTel `trace_id`, and run-over-run Eval Diff comparison.
  - *Verify:* `npm run build` + Playwright smoke check passes cleanly against the running backend.
- **Milestone M5 — Helm (`kind`) + Terraform Validation (Days 16–18):**
  - Author Helm chart + `values-kind.yaml` and Terraform modules.
  - *Verify:* `kind create cluster`, `helm install kestrel ./infra/helm/kestrel -f values-kind.yaml`, verify rolling upgrade + HPA + `/metrics` scrape, and pass `terraform validate`.

---

## 10. Open-Source Release & Benchmark Verification Checklist

Publish only metrics actually measured and archived under `/artifacts/benchmarks/` before tagging `v0.1.0`:
- [ ] **Community Files:** `LICENSE` (Apache-2.0), `CONTRIBUTING.md`, `SECURITY.md`, issue/PR templates, and 1-command `docker compose up` quickstart verified on a clean checkout.
- [ ] **Ablation Benchmark (`artifacts/benchmarks/ablation.json`):** Measured `context_precision`, `context_recall`, `faithfulness`, and `p95` retrieval latency across dense-only, hybrid RRF, and hybrid RRF + cross-encoder configurations.
- [ ] **`pgvector` Storage & Query Plan Proof:** Recorded index sizes and query plans comparing `vector(1536)` vs `halfvec(1536)` via `pg_relation_size()` and `EXPLAIN (ANALYZE, BUFFERS)`.
- [ ] **CI & Telemetry Verification:** Verified PR workflow catching an intentional prompt/chunk regression, plus Jaeger trace and `kubectl get pods,hpa` verification screenshots for `README.md`.
