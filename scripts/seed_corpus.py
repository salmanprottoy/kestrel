"""Deterministic seed script generating and ingesting 120 technical Markdown docs."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import asyncpg

from kestrel.adapters.chunker import StructuralChunker
from kestrel.adapters.llm_provider import build_llm_adapter
from kestrel.adapters.postgres_hybrid import PostgresHybridAdapter
from kestrel.application.ingest_service import IngestService
from kestrel.config import Settings
from kestrel.domain.models import DocType


@dataclass(frozen=True)
class TopicSpec:
    """Metadata specification for one seeded technical document."""

    topic: str
    title: str
    summary: str
    key_terms: tuple[str, ...]
    snippet_lang: str
    snippet: str


@dataclass(frozen=True)
class CategorySpec:
    """Category definition containing ten distinct technical document topics."""

    category: str
    tier: str
    domain_context: str
    ops_focus: str
    topics: tuple[TopicSpec, ...]


def _build_categories() -> tuple[CategorySpec, ...]:
    return (
        CategorySpec(
            category="postgresql",
            tier="core",
            domain_context="relational storage, MVCC concurrency, and query planning",
            ops_focus="connection pooling, vacuuming, and WAL durability",
            topics=(
                TopicSpec(
                    "mvcc-snapshots",
                    "PostgreSQL MVCC Snapshot Isolation",
                    "Tracks tuple visibility with transaction IDs xmin and xmax.",
                    ("mvcc", "xmin", "xmax", "snapshot", "dead-tuples"),
                    "sql",
                    "SELECT relname, n_live_tup, n_dead_tup\n"
                    "FROM pg_stat_user_tables\nORDER BY n_dead_tup DESC;",
                ),
                TopicSpec(
                    "gin-full-text",
                    "PostgreSQL GIN Indexes for Full-Text Search",
                    "Builds inverted posting lists over generated tsvector columns.",
                    ("gin", "tsvector", "plainto_tsquery", "ts_rank_cd", "fastupdate"),
                    "sql",
                    "CREATE INDEX CONCURRENTLY idx_chunks_fts_gin\n"
                    "ON document_chunks USING gin (search_vector);",
                ),
                TopicSpec(
                    "jsonb-containment",
                    "JSONB Containment and Metadata Pre-Filtering",
                    "Uses the @> operator with GIN indexes to filter structured metadata.",
                    ("jsonb", "containment", "metadata", "gin", "selectivity"),
                    "sql",
                    "SELECT id FROM document_chunks\n"
                    "WHERE metadata @> '{\"category\": \"pgvector\"}'::jsonb;",
                ),
                TopicSpec(
                    "autovacuum-tuning",
                    "Autovacuum Tuning for Churn-Heavy Tables",
                    "Prevents bloat and transaction ID wraparound on chunk replacement.",
                    ("autovacuum", "freeze", "scale_factor", "bloat", "analyze"),
                    "sql",
                    "ALTER TABLE document_chunks SET (\n"
                    "  autovacuum_vacuum_scale_factor = 0.05\n);",
                ),
                TopicSpec(
                    "concurrent-indexes",
                    "Zero-Downtime Concurrent Index Builds",
                    "Creates and drops indexes without blocking writes inside Alembic.",
                    ("concurrently", "autocommit", "alembic", "share-update-exclusive"),
                    "python",
                    "with op.get_context().autocommit_block():\n"
                    "    op.execute('CREATE INDEX CONCURRENTLY IF NOT EXISTS ...')",
                ),
                TopicSpec(
                    "asyncpg-pooling",
                    "AsyncPG Connection Pool Sizing",
                    "Balances concurrency, command timeouts, and backend memory.",
                    ("asyncpg", "pool", "min_size", "max_size", "command_timeout"),
                    "python",
                    "pool = await asyncpg.create_pool(\n"
                    "    dsn=dsn, min_size=1, max_size=10, command_timeout=5.0\n)",
                ),
                TopicSpec(
                    "explain-analyze-buffers",
                    "Reading EXPLAIN ANALYZE BUFFERS Plans",
                    "Separates shared buffer hits from physical disk reads and sorts.",
                    ("explain", "buffers", "shared-hit", "shared-read", "bitmap-scan"),
                    "sql",
                    "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)\n"
                    "SELECT id FROM document_chunks LIMIT 20;",
                ),
                TopicSpec(
                    "wal-checkpoints",
                    "WAL Durability and Checkpoint Smoothing",
                    "Spreads dirty page flushes across checkpoint_completion_target.",
                    ("wal", "checkpoint", "fsync", "max_wal_size", "write-amplification"),
                    "ini",
                    "checkpoint_completion_target = 0.9\nmax_wal_size = 2GB\nwal_compression = on",
                ),
                TopicSpec(
                    "generated-tsvector",
                    "Stored Generated TSVector Columns",
                    "Assigns weighted search tokens across headings and body text.",
                    ("generated-always", "setweight", "to_tsvector", "english", "coalesce"),
                    "sql",
                    "search_vector TSVECTOR GENERATED ALWAYS AS (\n"
                    "  setweight(to_tsvector('english', coalesce(metadata->>'h1', '')), 'A') ||\n"
                    "  setweight(to_tsvector('english', content), 'B')\n) STORED",
                ),
                TopicSpec(
                    "transactional-upserts",
                    "Atomic Document Upserts with Chunk Replacement",
                    "Preserves canonical document UUIDs while swapping chunk rows.",
                    ("on-conflict", "returning", "foreign-key", "cascade", "executemany"),
                    "sql",
                    "INSERT INTO documents (id, source_uri, title, doc_type, content_hash)\n"
                    "VALUES ($1, $2, $3, $4, $5)\nON CONFLICT (source_uri) DO UPDATE ...",
                ),
            ),
        ),
        CategorySpec(
            category="pgvector",
            tier="core",
            domain_context="approximate nearest neighbor search inside PostgreSQL",
            ops_focus="HNSW memory footprint, recall curves, and iterative scans",
            topics=(
                TopicSpec(
                    "halfvec-storage",
                    "Halfvec 16-Bit Embedding Storage",
                    "Cuts vector column and HNSW graph RAM in half versus float32.",
                    ("halfvec", "float16", "1536", "cosine", "memory-footprint"),
                    "sql",
                    "CREATE TABLE document_chunks (\n"
                    "  embedding HALFVEC(1536) NOT NULL\n);",
                ),
                TopicSpec(
                    "hnsw-graph-params",
                    "HNSW m and ef_construction Tuning",
                    "Controls graph connectivity, build time, and recall ceiling.",
                    ("hnsw", "m=16", "ef_construction=64", "halfvec_cosine_ops", "graph"),
                    "sql",
                    "CREATE INDEX idx_chunks_embedding_hnsw\n"
                    "ON document_chunks USING hnsw (embedding halfvec_cosine_ops)\n"
                    "WITH (m = 16, ef_construction = 64);",
                ),
                TopicSpec(
                    "ef-search-latency",
                    "Dynamic hnsw.ef_search Per-Query Tuning",
                    "Balances p95 latency against Recall@K using SET LOCAL.",
                    ("ef_search", "set-local", "recall", "p95-latency", "transaction"),
                    "sql",
                    "BEGIN;\nSET LOCAL hnsw.ef_search = 100;\n"
                    "SELECT id FROM document_chunks ORDER BY embedding <=> $1 LIMIT 20;\nCOMMIT;",
                ),
                TopicSpec(
                    "filtered-hnsw-recall",
                    "Mitigating Recall Loss on Filtered HNSW Scans",
                    "Handles sparse metadata predicates without silent under-fetching.",
                    ("filtering", "over-fetch", "candidate_k", "iterative-scan", "selectivity"),
                    "sql",
                    "SELECT id, 1 - (embedding <=> $1) AS semantic_score\n"
                    "FROM document_chunks WHERE metadata @> $2::jsonb\n"
                    "ORDER BY embedding <=> $1 LIMIT 40;",
                ),
                TopicSpec(
                    "cosine-distance-operator",
                    "Cosine Distance Operator and Normalization",
                    "Maps <=> distance into bounded semantic similarity scores.",
                    ("cosine-distance", "l2-norm", "unit-vector", "operator-class"),
                    "python",
                    "norm = math.sqrt(sum(v * v for v in vec))\n"
                    "unit = [v / norm for v in vec]",
                ),
                TopicSpec(
                    "hnsw-vs-ivfflat",
                    "Comparing HNSW and IVFFlat Indexes",
                    "Evaluates recall stability without retraining centroids.",
                    ("hnsw", "ivfflat", "centroids", "probes", "incremental-writes"),
                    "text",
                    "HNSW: higher recall, incremental inserts, higher RAM.\n"
                    "IVFFlat: smaller build memory, requires periodic REINDEX.",
                ),
                TopicSpec(
                    "maintenance-work-mem",
                    "Sizing maintenance_work_mem for Vector Index Builds",
                    "Keeps the entire HNSW graph resident in memory during builds.",
                    ("maintenance_work_mem", "graph-build", "spill-to-disk", "parallel-workers"),
                    "sql",
                    "SET maintenance_work_mem = '2GB';\n"
                    "SET max_parallel_maintenance_workers = 4;",
                ),
                TopicSpec(
                    "vector-extension-health",
                    "Validating pgvector Extension Readiness",
                    "Queries pg_extension during API readiness checks.",
                    ("pg_extension", "extversion", "readyz", "vector", "healthcheck"),
                    "sql",
                    "SELECT extversion FROM pg_extension WHERE extname = 'vector';",
                ),
                TopicSpec(
                    "quantization-tradeoffs",
                    "Binary and Scalar Quantization Trade-Offs",
                    "Compares halfvec precision retention with bit-packed vectors.",
                    ("quantization", "halfvec", "binary", "oversampling", "recall-drop"),
                    "text",
                    "float32 (6KB/vec) -> halfvec (3KB/vec) -> binary (192B/vec + rescore)",
                ),
                TopicSpec(
                    "analyze-planner-stats",
                    "Running ANALYZE After Bulk Vector Ingestion",
                    "Refreshes pg_statistic histograms for HNSW and GIN cost estimation.",
                    ("analyze", "pg_statistic", "planner-cost", "bulk-ingest", "row-estimate"),
                    "sql",
                    "ANALYZE documents;\nANALYZE document_chunks;",
                ),
            ),
        ),
        CategorySpec(
            category="retrieval",
            tier="core",
            domain_context="hybrid dense and lexical ranking pipelines",
            ops_focus="rank fusion calibration, chunking boundaries, and candidate budgets",
            topics=(
                TopicSpec(
                    "reciprocal-rank-fusion",
                    "Weighted Reciprocal Rank Fusion Formula",
                    "Combines semantic and lexical rank positions without score scaling.",
                    ("rrf", "alpha", "k=60", "full-outer-join", "rank-fusion"),
                    "sql",
                    "alpha * COALESCE(1.0 / (60 + s.rank), 0.0)\n"
                    "+ (1.0 - alpha) * COALESCE(1.0 / (60 + k.rank), 0.0) AS rrf_score",
                ),
                TopicSpec(
                    "structural-markdown-chunking",
                    "Structural Markdown Chunking with Heading Hierarchy",
                    "Preserves ATX H1-H3 metadata and fenced code blocks.",
                    ("chunking", "markdown", "h1", "h2", "fenced-code", "overlap"),
                    "python",
                    "chunker = StructuralChunker(\n"
                    "    ChunkerConfig(chunk_size_tokens=350, chunk_overlap_tokens=50)\n)",
                ),
                TopicSpec(
                    "alpha-weighting-tuning",
                    "Calibrating Hybrid Alpha Between Dense and BM25-Style FTS",
                    "Shifts weight toward lexical matching for identifiers and error codes.",
                    ("alpha", "semantic", "lexical", "exact-match", "ablation"),
                    "json",
                    "{\"alpha\": 0.5, \"candidate_k\": 40, \"top_k\": 5}",
                ),
                TopicSpec(
                    "candidate-k-budgeting",
                    "Sizing candidate_k Over-Fetch Budgets",
                    "Widens top-N candidate pools before rank fusion and filtering.",
                    ("candidate_k", "top_k", "over-fetch", "latency", "recall-ceiling"),
                    "python",
                    "candidate_k = max(top_k * 4, 20)",
                ),
                TopicSpec(
                    "overlap-window-design",
                    "Token Overlap Windows for Cross-Boundary Context",
                    "Carries trailing tokens forward so facts spanning splits remain intact.",
                    ("overlap", "whitespace-aligned", "token-budget", "boundary"),
                    "text",
                    "chunk_size_tokens=350, chunk_overlap_tokens=50 (~14% overlap)",
                ),
                TopicSpec(
                    "content-hash-dedup",
                    "Idempotent Ingestion via Scoped SHA-256 Content Hashes",
                    "Skips re-chunking and embedding when source content is unchanged.",
                    ("sha256", "idempotent", "content_hash", "skip", "incremental"),
                    "python",
                    "digest = hashlib.sha256(f'{doc_type}:{content}'.encode()).hexdigest()",
                ),
                TopicSpec(
                    "earned-reranking-gate",
                    "Earned Cross-Encoder Reranking Gate",
                    "Keeps reranking disabled until ablations prove >10% precision gain.",
                    ("reranker", "cross-encoder", "ablation", "context_precision", "adr-003"),
                    "env",
                    "ENABLE_RERANKER=false\n# Enable only when baseline precision < 0.75",
                ),
                TopicSpec(
                    "pdf-page-chunking",
                    "Form-Feed Page Boundaries for Structured PDFs",
                    "Tracks 1-indexed page numbers in chunk metadata for citations.",
                    ("structured_pdf", "page", "form-feed", "citation", "metadata"),
                    "python",
                    "for page_num, page_text in enumerate(content.split('\\f'), start=1):\n"
                    "    meta = {**base_meta, 'page': page_num}",
                ),
                TopicSpec(
                    "exact-identifier-queries",
                    "Retrieving Exact Error Codes and Config Flags",
                    "Ensures literal tokens survive stopwords and tokenization rules.",
                    ("identifiers", "flags", "plainto_tsquery", "lexical-fallback"),
                    "text",
                    "Query: OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
                ),
                TopicSpec(
                    "batched-embedding-calls",
                    "Batched Embedding Throughput and Backpressure",
                    "Groups chunk texts into bounded batches before provider calls.",
                    ("batch_size", "embed", "throughput", "backpressure", "timeouts"),
                    "python",
                    "for start in range(0, len(chunks), batch_size):\n"
                    "    vectors.extend(await llm.embed(batch_texts))",
                ),
            ),
        ),
        CategorySpec(
            category="rag_architecture",
            tier="architecture",
            domain_context="grounded question answering and hexagonal service boundaries",
            ops_focus="citation integrity, abstention invariants, and degraded modes",
            topics=(
                TopicSpec(
                    "hexagonal-boundaries",
                    "Hexagonal Architecture for RAG Backends",
                    "Isolates pure domain models and port protocols from adapters.",
                    ("hexagonal", "ports", "adapters", "domain", "ast-guard"),
                    "text",
                    "domain/ <- application/ <- adapters/ & entrypoints/",
                ),
                TopicSpec(
                    "citation-invariants",
                    "Enforcing Citation Invariants on Grounded Responses",
                    "Rejects grounded=True outputs that omit chunk citations.",
                    ("citation", "grounded", "model_validator", "chunk_id", "excerpt"),
                    "python",
                    "if self.grounded and not self.citations:\n"
                    "    raise ValueError('Grounded responses must include citations.')",
                ),
                TopicSpec(
                    "structured-abstention",
                    "Structured Abstention Reasons for Insufficient Evidence",
                    "Distinguishes missing candidates from weak grounding confidence.",
                    ("abstention", "no_candidates", "insufficient_evidence", "confidence-floor"),
                    "python",
                    "GroundedResponse(\n"
                    "    answer='Insufficient evidence.', grounded=False,\n"
                    "    abstention_reason=AbstentionReason.NO_CANDIDATES,\n)",
                ),
                TopicSpec(
                    "prompt-injection-isolation",
                    "Isolating Untrusted Retrieved Context Against Injection",
                    "Wraps chunks in XML delimiters and neutralizes closing tags.",
                    ("prompt-injection", "retrieved_context", "escaping", "untrusted-data"),
                    "xml",
                    "<retrieved_context>\n"
                    "  <chunk id=\"42\" source_uri=\"docs/guide.md\">...</chunk>\n"
                    "</retrieved_context>",
                ),
                TopicSpec(
                    "circuit-breaker-degradation",
                    "Circuit Breakers and Cited Degraded Fallback",
                    "Protects latency SLOs when upstream chat providers fail repeatedly.",
                    ("circuit-breaker", "half-open", "degraded", "fallback", "tenacity"),
                    "python",
                    "breaker = CircuitBreaker(failure_threshold=3, recovery_timeout_seconds=30.0)",
                ),
                TopicSpec(
                    "query-reformulation-policy",
                    "Bounded Query Reformulation for Low-Recall Queries",
                    "Rewrites queries once or twice before triggering abstention.",
                    ("reformulation", "retry", "attempts", "recall", "bounded-loop"),
                    "python",
                    "rewritten = await llm.reformulate_query(query, attempt=2)",
                ),
                TopicSpec(
                    "openai-compatible-providers",
                    "Swapping Local Ollama and Hosted OpenAI-Compatible Endpoints",
                    "Keeps provider configuration declarative behind LLMPort.",
                    ("ollama", "openai_compatible", "deterministic", "embedding_dim"),
                    "env",
                    "LLM_PROVIDER=ollama\nLLM_BASE_URL=http://localhost:11434/v1",
                ),
                TopicSpec(
                    "deterministic-ci-mode",
                    "Offline Deterministic Embeddings for Reproducible CI",
                    "Uses signed blake2b feature hashing with zero external API calls.",
                    ("deterministic", "blake2b", "ci", "l2-normalize", "offline"),
                    "python",
                    "digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()",
                ),
                TopicSpec(
                    "embedding-dimension-alignment",
                    "Aligning Upstream Embedding Dimensions to Schema Contracts",
                    "Pads or truncates vectors and renormalizes to unit length.",
                    ("embedding_dim", "pad", "truncate", "renormalize", "halfvec-1536"),
                    "python",
                    "if len(vec) > target_dim:\n    return _l2_normalize(vec[:target_dim])",
                ),
                TopicSpec(
                    "read-write-separation",
                    "Separating Ingestion Paths from Low-Latency Query Paths",
                    "Keeps embedding batch jobs from starving interactive search.",
                    ("ingest", "search", "bulkhead", "pool-isolation", "slo"),
                    "text",
                    "POST /v1/ingest -> batch embedding + transaction\n"
                    "POST /v1/search -> single embed + SET LOCAL ef_search",
                ),
            ),
        ),
        CategorySpec(
            category="mcp",
            tier="architecture",
            domain_context="Model Context Protocol servers and Streamable HTTP transports",
            ops_focus="schema contracts, stateless scaling, and tool safety",
            topics=(
                TopicSpec(
                    "streamable-http-transport",
                    "MCP Streamable HTTP Transport Fundamentals",
                    "Exposes tool endpoints over standard HTTP for Kubernetes ingress.",
                    ("mcp", "streamable-http", "fastmcp", "ingress", "stateless"),
                    "python",
                    "mcp = FastMCP('kestrel')\n"
                    "# Mounted via Streamable HTTP transport",
                ),
                TopicSpec(
                    "tool-contract-design",
                    "Typed Tool Contracts for search_knowledge_base",
                    "Returns structured JSON candidates with chunk IDs and RRF scores.",
                    ("search_knowledge_base", "pydantic", "schema", "citations", "tool"),
                    "json",
                    "{\"query\": \"halfvec RAM\", \"top_k\": 5, \"alpha\": 0.5}",
                ),
                TopicSpec(
                    "grounded-agent-tool",
                    "Exposing ask_grounded_agent with Abstention Semantics",
                    "Returns explicit grounded flags so clients never fabricate answers.",
                    ("ask_grounded_agent", "grounded", "abstention_reason", "trace_id"),
                    "json",
                    "{\"grounded\": false, \"abstention_reason\": \"no_candidates\"}",
                ),
                TopicSpec(
                    "fastmcp-telemetry-mode",
                    "Configuring Native FastMCP OpenTelemetry Instrumentation",
                    "Emits tool invocation spans aligned with FastAPI trace contexts.",
                    ("fastmcp", "telemetry", "native", "traceparent", "otel"),
                    "env",
                    "FASTMCP_TELEMETRY_MODE=native",
                ),
                TopicSpec(
                    "mcp-status-health",
                    "Health and Capability Discovery via kestrel_status",
                    "Lets orchestrators verify server version and active feature flags.",
                    ("kestrel_status", "readiness", "capabilities", "version"),
                    "python",
                    "@mcp.tool()\nasync def kestrel_status() -> dict[str, str]:\n"
                    "    return {'status': 'ok', 'version': '0.1.0'}",
                ),
                TopicSpec(
                    "read-only-tool-scopes",
                    "Least-Privilege Separation of Query and Ingest MCP Tools",
                    "Exposes read-only search tools to external coding agents.",
                    ("least-privilege", "read-only", "rbac", "authorization", "tool-scope"),
                    "text",
                    "Agent role: search_knowledge_base, ask_grounded_agent, kestrel_status\n"
                    "Admin role: POST /v1/ingest",
                ),
                TopicSpec(
                    "mcp-error-envelopes",
                    "Actionable Error Envelopes Without Stack Trace Leaks",
                    "Returns bounded retryable error codes when backends degrade.",
                    ("error-envelope", "retryable", "503", "validation", "sanitization"),
                    "json",
                    "{\"error\": \"database_unreachable\", \"retryable\": true}",
                ),
                TopicSpec(
                    "mcp-rate-limiting",
                    "Per-Client Rate Limiting and Token Budgets",
                    "Prevents runaway tool loops from exhausting embedding quotas.",
                    ("rate-limit", "quota", "burst", "loop-guard", "token-budget"),
                    "yaml",
                    "limits:\n  requests_per_minute: 60\n  max_top_k: 20",
                ),
                TopicSpec(
                    "mcp-versioning-policy",
                    "Backward-Compatible Evolution of MCP Tool Schemas",
                    "Adds optional fields with defaults before deprecating legacy inputs.",
                    ("versioning", "deprecation", "additive-schema", "compatibility"),
                    "text",
                    "Never rename or remove required tool inputs inside v1.",
                ),
                TopicSpec(
                    "mcp-payload-limits",
                    "Bounding MCP Tool Payload Sizes for Context Windows",
                    "Caps excerpts and candidate counts to prevent context flooding.",
                    ("payload-size", "excerpt", "max-chars", "context-window"),
                    "python",
                    "MAX_EXCERPT_CHARS = 280\nMAX_TOP_K = 20",
                ),
            ),
        ),
        CategorySpec(
            category="langgraph",
            tier="architecture",
            domain_context="stateful corrective RAG agent workflows",
            ops_focus="deterministic routing, retry bounds, and trace correlation",
            topics=(
                TopicSpec(
                    "corrective-rag-graph",
                    "Corrective RAG State Graph Topology",
                    "Routes retrieve -> grade -> generate or reformulate -> abstain.",
                    ("langgraph", "crag", "state-graph", "conditional-edge", "grading"),
                    "text",
                    "retrieve -> grade_documents -> [generate | reformulate | abstain]",
                ),
                TopicSpec(
                    "typed-graph-state",
                    "Designing Immutable Typed State Schemas",
                    "Carries query, candidates, attempts, and trace ID cleanly.",
                    ("typeddict", "pydantic-state", "reducer", "attempts", "candidates"),
                    "python",
                    "class RAGState(TypedDict):\n"
                    "    query: str\n    attempts: int\n    candidates: list[RetrievedCandidate]",
                ),
                TopicSpec(
                    "bounded-retry-edges",
                    "Preventing Infinite Cycles with Attempt Counters",
                    "Enforces MAX_ATTEMPTS before transitioning to abstention.",
                    ("max-attempts", "cycle-guard", "termination", "abstention"),
                    "python",
                    "def route_after_grade(state: RAGState) -> str:\n"
                    "    return 'reformulate' if state['attempts'] < 2 else 'abstain'",
                ),
                TopicSpec(
                    "document-grading-node",
                    "Grading Retrieved Candidate Relevance Before Generation",
                    "Filters off-topic chunks before passing context to synthesis.",
                    ("grading", "relevance", "precision", "noise-reduction", "filter"),
                    "text",
                    "Keep only chunks directly answering the question intent.",
                ),
                TopicSpec(
                    "citation-verification-node",
                    "Post-Generation Citation Grounding Verification",
                    "Cross-checks cited chunk IDs against retrieved candidate IDs.",
                    ("citation-check", "hallucination", "allowlist", "grounded"),
                    "python",
                    "valid_ids = {c.chunk_id for c in candidates}\n"
                    "assert all(cit.chunk_id in valid_ids for cit in response.citations)",
                ),
                TopicSpec(
                    "async-node-execution",
                    "Non-Blocking Async I/O Inside LangGraph Nodes",
                    "Avoids blocking the FastAPI event loop during DB and LLM calls.",
                    ("asyncio", "async-node", "event-loop", "timeout", "cancellation"),
                    "python",
                    "async def retrieve_node(state: RAGState) -> dict[str, Any]:\n"
                    "    res = await query_service.search(state['query'])\n"
                    "    return {'candidates': res.results}",
                ),
                TopicSpec(
                    "node-span-instrumentation",
                    "Emitting Per-Node Latency Spans Without Raw Prompts",
                    "Tags spans with node name, attempt index, and candidate count.",
                    ("otel", "span", "node-latency", "pii-safe", "attempt"),
                    "python",
                    "span.set_attribute('rag.attempt', state['attempts'])\n"
                    "span.set_attribute('rag.candidate_count', len(candidates))",
                ),
                TopicSpec(
                    "unit-testing-nodes",
                    "Unit Testing Graph Nodes with Fake Ports",
                    "Tests branching logic deterministically without live models.",
                    ("fake-port", "pytest-asyncio", "branch-coverage", "determinism"),
                    "python",
                    "assert await route_after_grade({'attempts': 2, 'relevant': []}) == 'abstain'",
                ),
                TopicSpec(
                    "fallback-branching",
                    "Graceful Degradation Branches on Provider Timeouts",
                    "Routes failed LLM synthesis to cited excerpt responses.",
                    ("fallback", "degraded", "timeout", "cited-excerpts", "resilience"),
                    "text",
                    "On CircuitBreakerOpenError -> emit degraded=True cited excerpts.",
                ),
                TopicSpec(
                    "checkpoint-state-hygiene",
                    "Keeping Graph Checkpoints Free of Sensitive Payloads",
                    "Stores IDs and scores rather than full source documents.",
                    ("checkpoint", "minimized-state", "data-retention", "privacy"),
                    "text",
                    "Store chunk_id references in persistent checkpoints when possible.",
                ),
            ),
        ),
        CategorySpec(
            category="observability",
            tier="operations",
            domain_context="Prometheus metrics, Grafana dashboards, and SLO alerting",
            ops_focus="latency histograms, cardinality control, and error budgets",
            topics=(
                TopicSpec(
                    "retrieval-slo-histograms",
                    "Tracking Retrieval Latency SLOs with Histograms",
                    "Observes hybrid search duration in seconds for p50/p95/p99 queries.",
                    ("prometheus", "histogram", "p95", "slo", "200ms"),
                    "promql",
                    "histogram_quantile(0.95,\n"
                    "  sum(rate(kestrel_retrieval_duration_seconds_bucket[5m])) by (le))",
                ),
                TopicSpec(
                    "label-cardinality-discipline",
                    "Controlling Prometheus Label Cardinality",
                    "Restricts labels to bounded sets like method, path, and status.",
                    ("cardinality", "labels", "tsdb", "memory", "bounded-values"),
                    "python",
                    "Counter('kestrel_http_requests_total', '...',\n"
                    "        labelnames=('method', 'path', 'status'))",
                ),
                TopicSpec(
                    "prometheus-scrape-config",
                    "Configuring Prometheus Scrape Jobs for API and Collector",
                    "Scrapes kestrel-api /metrics and otel-collector port 8889.",
                    ("scrape_interval", "metrics_path", "host.docker.internal", "8889"),
                    "yaml",
                    "scrape_configs:\n  - job_name: kestrel-api\n"
                    "    static_configs:\n      - targets: ['host.docker.internal:8000']",
                ),
                TopicSpec(
                    "grafana-provisioning",
                    "Declarative Grafana Datasource Provisioning",
                    "Bootstraps Prometheus and Jaeger datasources via mounted YAML.",
                    ("grafana", "provisioning", "datasources", "anonymous-viewer"),
                    "yaml",
                    "datasources:\n  - name: Prometheus\n    type: prometheus\n"
                    "    url: http://prometheus:9090",
                ),
                TopicSpec(
                    "error-budget-burn-alerts",
                    "Multi-Window Error Budget Burn Rate Alerts",
                    "Detects fast and slow SLO consumption without noisy paging.",
                    ("error-budget", "burn-rate", "alerting", "multi-window", "availability"),
                    "promql",
                    "sum(rate(kestrel_http_requests_total{status=~'5..'}[5m]))\n"
                    "/ sum(rate(kestrel_http_requests_total[5m])) > 0.02",
                ),
                TopicSpec(
                    "db-pool-metrics",
                    "Monitoring PostgreSQL Pool Saturation and Wait Times",
                    "Surfaces pool exhaustion before p95 latency breaches thresholds.",
                    ("pool-saturation", "acquire-time", "idle-conns", "max_size"),
                    "text",
                    "Watch active_conns / max_size > 0.8 sustained over 5 minutes.",
                ),
                TopicSpec(
                    "red-golden-signals",
                    "Applying RED Signals to Search and Ingest Endpoints",
                    "Measures request rate, error ratio, and duration distributions.",
                    ("red-signals", "rate", "errors", "duration", "dashboards"),
                    "text",
                    "Rate: req/s | Errors: 5xx/422 ratio | Duration: p50/p95/p99 ms",
                ),
                TopicSpec(
                    "structured-log-hygiene",
                    "Structured Logging Without Prompt or Document Leaks",
                    "Logs exception class names and numeric counts instead of payloads.",
                    ("logging", "pii", "exception-type", "redaction", "audit"),
                    "python",
                    "logger.warning('Search DB error: %s', type(exc).__name__)",
                ),
                TopicSpec(
                    "collector-health-endpoint",
                    "Monitoring OpenTelemetry Collector Health on Port 13133",
                    "Uses the health_check extension for liveness verification.",
                    ("13133", "health_check", "otel-collector", "pipeline"),
                    "bash",
                    "curl -sf http://localhost:13133/",
                ),
                TopicSpec(
                    "alert-runbook-linking",
                    "Pairing Every Alert Rule with an Actionable Runbook",
                    "Links firing alerts to specific mitigation steps and dashboards.",
                    ("runbook", "incident", "mitigation", "triage", "on-call"),
                    "text",
                    "High p95 search latency -> check ef_search, ANALYZE age, and pool wait.",
                ),
            ),
        ),
        CategorySpec(
            category="opentelemetry",
            tier="operations",
            domain_context="distributed tracing and PII-safe GenAI telemetry",
            ops_focus="OTLP pipelines, span attributes, and trace ID correlation",
            topics=(
                TopicSpec(
                    "pii-capture-suppression",
                    "Suppressing Raw Message Content in GenAI Telemetry",
                    "Defaults OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT to false.",
                    ("pii", "genai", "capture_message_content", "false", "compliance"),
                    "env",
                    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false",
                ),
                TopicSpec(
                    "hybrid-search-span",
                    "Designing the kestrel.hybrid_search Span Contract",
                    "Attaches top_k, candidate_k, alpha, ef_search, and duration_ms.",
                    ("kestrel.hybrid_search", "span-attributes", "has_filter", "result_count"),
                    "python",
                    "span.set_attribute('ef_search', resolved_ef_search)\n"
                    "span.set_attribute('result_count', len(candidates))",
                ),
                TopicSpec(
                    "otlp-collector-pipeline",
                    "Configuring OTLP gRPC and HTTP Collector Pipelines",
                    "Receives spans on 4317/4318 and exports to Jaeger and Prometheus.",
                    ("otlp", "grpc", "4317", "4318", "batch", "memory_limiter"),
                    "yaml",
                    "service:\n  pipelines:\n    traces:\n"
                    "      receivers: [otlp]\n      exporters: [otlp/jaeger]",
                ),
                TopicSpec(
                    "trace-id-correlation",
                    "Returning Hex Trace IDs in Search API Responses",
                    "Connects UI playground calls directly to Jaeger trace views.",
                    ("trace_id", "hex", "jaeger", "correlation", "span_context"),
                    "python",
                    "ctx = span.get_span_context()\n"
                    "trace_id = format(ctx.trace_id, '032x') if ctx.is_valid else None",
                ),
                TopicSpec(
                    "batch-span-processor",
                    "Non-Blocking Span Export with BatchSpanProcessor",
                    "Prevents exporter stalls from inflating HTTP request latency.",
                    ("batchspanprocessor", "queue-size", "export-interval", "backpressure"),
                    "python",
                    "provider.add_span_processor(BatchSpanProcessor(exporter))",
                ),
                TopicSpec(
                    "fastapi-auto-instrument",
                    "Instrumenting FastAPI Middleware with TracerProvider",
                    "Propagates W3C traceparent headers into application spans.",
                    ("fastapi-instrumentor", "traceparent", "w3c", "context-propagation"),
                    "python",
                    "FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)",
                ),
                TopicSpec(
                    "empty-endpoint-graceful",
                    "Gracefully Skipping OTLP Export When Endpoint Is Unset",
                    "Keeps unit tests and air-gapped runs free of network failures.",
                    ("otlp-endpoint", "noop", "unit-tests", "offline"),
                    "python",
                    "if endpoint:\n    exporter = OTLPSpanExporter(endpoint=endpoint)",
                ),
                TopicSpec(
                    "memory-limiter-processor",
                    "Protecting Collector Pods with the Memory Limiter Processor",
                    "Refuses excess span batches before hitting container OOMKill.",
                    ("memory_limiter", "oomkill", "check_interval", "spike_limit_mib"),
                    "yaml",
                    "processors:\n  memory_limiter:\n    check_interval: 1s\n    limit_mib: 512",
                ),
                TopicSpec(
                    "resource-service-naming",
                    "Consistent Resource Naming Across API and MCP Services",
                    "Separates kestrel-api and kestrel-mcp traces in Jaeger.",
                    ("service.name", "resource", "kestrel-api", "kestrel-mcp"),
                    "python",
                    "resource = Resource.create({'service.name': settings.otel_service_name})",
                ),
                TopicSpec(
                    "tail-sampling-strategy",
                    "Sampling Slow and Errored Retrieval Traces at 100%",
                    "Controls trace storage costs while preserving latency outliers.",
                    ("tail-sampling", "outliers", "errors", "storage-cost", "retention"),
                    "text",
                    "Keep 100% of errors and traces > 200ms; sample 10% of fast nominal.",
                ),
            ),
        ),
        CategorySpec(
            category="kubernetes",
            tier="operations",
            domain_context="container orchestration, probes, and pod resilience",
            ops_focus="resource limits, graceful shutdown, and zero-downtime rollouts",
            topics=(
                TopicSpec(
                    "liveness-vs-readiness",
                    "Separating /healthz Liveness from /readyz Readiness Probes",
                    "Avoids restart loops when PostgreSQL experiences brief failovers.",
                    ("healthz", "readyz", "probe", "restart-loop", "traffic-drain"),
                    "yaml",
                    "livenessProbe:\n  httpGet: { path: /healthz, port: 8000 }\n"
                    "readinessProbe:\n  httpGet: { path: /readyz, port: 8000 }",
                ),
                TopicSpec(
                    "resource-requests-limits",
                    "Right-Sizing CPU and Memory Requests for FastAPI Workers",
                    "Prevents CFS throttling on embedding serialization workloads.",
                    ("requests", "limits", "cpu-throttling", "oom", "qos"),
                    "yaml",
                    "resources:\n  requests: { cpu: 250m, memory: 256Mi }\n"
                    "  limits: { cpu: 1000m, memory: 512Mi }",
                ),
                TopicSpec(
                    "graceful-sigterm-drain",
                    "Graceful SIGTERM Handling and Connection Pool Draining",
                    "Closes asyncpg pools cleanly after in-flight requests finish.",
                    ("sigterm", "prestop", "termination-grace-period", "drain"),
                    "yaml",
                    "terminationGracePeriodSeconds: 30",
                ),
                TopicSpec(
                    "pod-disruption-budgets",
                    "Protecting Availability with PodDisruptionBudgets",
                    "Ensures node drains leave at least one API replica serving.",
                    ("pdb", "minavailable", "eviction", "node-drain", "ha"),
                    "yaml",
                    "spec:\n  minAvailable: 1\n  selector:\n    matchLabels: { app: kestrel-api }",
                ),
                TopicSpec(
                    "network-policies",
                    "Zero-Trust NetworkPolicies Between API, MCP, and Postgres",
                    "Restricts port 5432 ingress solely to labeled Kestrel pods.",
                    ("networkpolicy", "ingress", "egress", "zero-trust", "5432"),
                    "yaml",
                    "ingress:\n  - from:\n      - podSelector:\n"
                    "          matchLabels: { app: kestrel-api }",
                ),
                TopicSpec(
                    "hpa-scaling-signals",
                    "Horizontal Pod Autoscaling for Burst Search Traffic",
                    "Scales stateless API and MCP pods while capping DB connections.",
                    ("hpa", "autoscaling", "replicas", "max-connections", "pgbouncer"),
                    "yaml",
                    "minReplicas: 2\nmaxReplicas: 6\n# Verify replicas * pool_max <= max_conns",
                ),
                TopicSpec(
                    "non-root-security-context",
                    "Running Containers Non-Root with Read-Only Root Filesystems",
                    "Drops Linux capabilities and disables privilege escalation.",
                    ("securitycontext", "runasnonroot", "readonlyrootfs", "capabilities"),
                    "yaml",
                    "securityContext:\n  runAsNonRoot: true\n"
                    "  allowPrivilegeEscalation: false\n  readOnlyRootFilesystem: true",
                ),
                TopicSpec(
                    "secret-env-injection",
                    "Injecting Database Credentials via Kubernetes Secrets",
                    "Keeps DSNs and API keys out of ConfigMaps and container images.",
                    ("secrets", "envfrom", "configmap", "rotation", "credentials"),
                    "yaml",
                    "env:\n  - name: DATABASE_URL\n    valueFrom:\n"
                    "      secretKeyRef: { name: kestrel-db, key: url }",
                ),
                TopicSpec(
                    "alembic-migration-job",
                    "Running Alembic Upgrades as a Pre-Rollout Job",
                    "Prevents concurrent pods from racing schema migrations on startup.",
                    ("job", "alembic", "pre-upgrade", "backofflimit", "idempotent"),
                    "yaml",
                    "kind: Job\ncommand: ['uv', 'run', 'alembic', 'upgrade', 'head']",
                ),
                TopicSpec(
                    "ingress-timeouts-sse",
                    "Ingress Timeout Tuning for Streamable HTTP MCP Calls",
                    "Prevents proxies from cutting off multi-step grounded agent calls.",
                    ("ingress", "proxy-read-timeout", "streamable-http", "keepalive"),
                    "yaml",
                    "annotations:\n  nginx.ingress.kubernetes.io/proxy-read-timeout: '120'",
                ),
            ),
        ),
        CategorySpec(
            category="helm",
            tier="operations",
            domain_context="templated Kubernetes chart packaging and release lifecycle",
            ops_focus="values schemas, atomic upgrades, and pre-upgrade hooks",
            topics=(
                TopicSpec(
                    "chart-values-schema",
                    "Validating Helm Values with values.schema.json",
                    "Catches invalid ef_search or replica counts before rendering.",
                    ("helm", "values.schema.json", "validation", "json-schema", "lint"),
                    "json",
                    "{\"properties\": {\"replicaCount\": {\"type\": \"integer\", \"minimum\": 1}}}",
                ),
                TopicSpec(
                    "helm-migration-hooks",
                    "Using pre-upgrade Hooks for Database Schema Migrations",
                    "Runs Alembic once per release before rolling Deployment pods.",
                    ("helm-hook", "pre-upgrade", "hook-weight", "hook-delete-policy"),
                    "yaml",
                    "annotations:\n  'helm.sh/hook': pre-upgrade\n"
                    "  'helm.sh/hook-delete-policy': before-hook-creation",
                ),
                TopicSpec(
                    "atomic-upgrade-rollback",
                    "Safe Releases with helm upgrade --atomic",
                    "Automatically rolls back failed deployments after timeout.",
                    ("atomic", "rollback", "wait", "timeout", "release-safety"),
                    "bash",
                    "helm upgrade --install kestrel ./charts/kestrel --atomic --timeout 5m",
                ),
                TopicSpec(
                    "environment-value-overlays",
                    "Structuring dev, staging, and prod Values Overlays",
                    "Overrides resource limits and telemetry endpoints per environment.",
                    ("values-dev.yaml", "values-prod.yaml", "overlays", "dry-run"),
                    "bash",
                    "helm template kestrel ./charts/kestrel -f values-prod.yaml",
                ),
                TopicSpec(
                    "named-template-helpers",
                    "Reusing Labels and Selectors via _helpers.tpl",
                    "Maintains consistent app.kubernetes.io metadata across manifests.",
                    ("_helpers.tpl", "define", "include", "nindent", "selectors"),
                    "gotmpl",
                    "{{- define \"kestrel.labels\" -}}\n"
                    "app.kubernetes.io/name: {{ .Chart.Name }}\n{{- end }}",
                ),
                TopicSpec(
                    "checksum-rollout-restart",
                    "Triggering Pod Restarts on ConfigMap Changes via Checksums",
                    "Hashes rendered config templates into pod template annotations.",
                    ("sha256sum", "checksum-config", "rollout", "configmap"),
                    "gotmpl",
                    "annotations:\n"
                    "  checksum/config: {{ include (print $.Template.BasePath '/cm.yaml') . "
                    "| sha256sum }}",
                ),
                TopicSpec(
                    "chart-unit-testing",
                    "Rendering and Asserting Manifests in CI",
                    "Runs helm lint and template checks against default and prod values.",
                    ("helm-lint", "ci", "manifest-assertion", "schema-check"),
                    "bash",
                    "helm lint ./charts/kestrel --strict",
                ),
                TopicSpec(
                    "oci-chart-publishing",
                    "Packaging and Signing Helm Charts in OCI Registries",
                    "Pins immutable chart versions alongside container image digests.",
                    ("oci", "registry", "semver", "digest", "reproducibility"),
                    "bash",
                    "helm push kestrel-0.1.0.tgz oci://ghcr.io/example/charts",
                ),
                TopicSpec(
                    "subchart-dependency-pinning",
                    "Pinning Chart Dependencies with Chart.lock",
                    "Prevents silent drift in bundled observability dependencies.",
                    ("chart.lock", "dependency", "version-pin", "reproducible"),
                    "bash",
                    "helm dependency build ./charts/kestrel",
                ),
                TopicSpec(
                    "helm-diff-review",
                    "Reviewing Infrastructure Blast Radius with helm diff",
                    "Previews exact Kubernetes manifest changes prior to promotion.",
                    ("helm-diff", "promotion", "change-review", "drift"),
                    "bash",
                    "helm diff upgrade kestrel ./charts/kestrel -f values-staging.yaml",
                ),
            ),
        ),
        CategorySpec(
            category="terraform",
            tier="operations",
            domain_context="declarative infrastructure as code and state management",
            ops_focus="remote locking, module boundaries, and drift detection",
            topics=(
                TopicSpec(
                    "remote-state-locking",
                    "Remote State Backends with Encryption and Locking",
                    "Prevents concurrent applies from corrupting cluster state.",
                    ("terraform", "backend", "state-lock", "encryption", "s3"),
                    "hcl",
                    "terraform {\n  backend \"s3\" { encrypt = true, use_lockfile = true }\n}",
                ),
                TopicSpec(
                    "provider-version-pinning",
                    "Pinning Provider Constraints and Commit Lockfiles",
                    "Commits .terraform.lock.hcl for reproducible CI plan runs.",
                    ("required_providers", "lockfile", "semver", "reproducibility"),
                    "hcl",
                    "required_version = \">= 1.9.0\"\n"
                    "required_providers { helm = { version = \"~> 2.15\" } }",
                ),
                TopicSpec(
                    "module-composition",
                    "Composing Networking, Database, and Cluster Modules",
                    "Separates volatile app releases from foundational VPC state.",
                    ("modules", "blast-radius", "vpc", "outputs", "interfaces"),
                    "hcl",
                    "module \"network\" { source = \"./modules/network\" }",
                ),
                TopicSpec(
                    "terraform-plan-artifacts",
                    "Archiving Saved Plan Files for Two-Stage Applies",
                    "Ensures apply executes the exact reviewed diff without drift.",
                    ("tfplan", "plan-out", "ci-cd", "approval", "drift"),
                    "bash",
                    "terraform plan -out=tfplan && terraform apply tfplan",
                ),
                TopicSpec(
                    "sensitive-variable-hygiene",
                    "Marking Secrets Sensitive and Excluding tfstate from Git",
                    "Prevents credential leakage into logs and version control.",
                    ("sensitive", "tfstate", "gitignore", "secret-manager"),
                    "hcl",
                    "variable \"db_password\" {\n  type = string\n  sensitive = true\n}",
                ),
                TopicSpec(
                    "drift-detection-cron",
                    "Scheduled Read-Only Plan Runs for Drift Detection",
                    "Alerts operators when manual console edits diverge from HCL.",
                    ("drift", "detailed-exitcode", "plan", "reconciliation"),
                    "bash",
                    "terraform plan -detailed-exitcode -input=false",
                ),
                TopicSpec(
                    "lifecycle-prevent-destroy",
                    "Guarding Persistent Volumes and Databases with prevent_destroy",
                    "Blocks accidental replacement of stateful PostgreSQL storage.",
                    ("lifecycle", "prevent_destroy", "stateful", "pgdata", "safety"),
                    "hcl",
                    "lifecycle {\n  prevent_destroy = true\n}",
                ),
                TopicSpec(
                    "terraform-fmt-validate",
                    "Enforcing Format, Validate, and Policy Checks in CI",
                    "Rejects unformatted or invalid HCL prior to plan credentials.",
                    ("fmt", "validate", "tflint", "policy", "ci-gate"),
                    "bash",
                    "terraform fmt -check -recursive && terraform validate",
                ),
                TopicSpec(
                    "workspace-isolation",
                    "Isolating Staging and Production State Files",
                    "Eliminates cross-environment blast radius during upgrades.",
                    ("workspaces", "state-isolation", "staging", "production"),
                    "text",
                    "Separate directories/backends per environment with strict IAM roles.",
                ),
                TopicSpec(
                    "tagged-resource-cost",
                    "Consistent Resource Tagging for FinOps Cost Attribution",
                    "Applies service, environment, and owner tags via default_tags.",
                    ("default_tags", "finops", "cost-attribution", "ownership"),
                    "hcl",
                    "default_tags {\n"
                    "  tags = { service = \"kestrel\", managed_by = \"terraform\" }\n"
                    "}",
                ),
            ),
        ),
        CategorySpec(
            category="evaluation_security",
            tier="architecture",
            domain_context="eval-first quality gates, benchmarks, and AppSec guardrails",
            ops_focus="honest metrics, golden datasets, and prompt-injection resilience",
            topics=(
                TopicSpec(
                    "four-layer-eval-gate",
                    "Four-Layer Evaluation Gate Architecture",
                    "Combines unit checks, retrieval recall, grounding, and SLOs.",
                    ("eval-gate", "faithfulness", "context_precision", "context_recall", "ci"),
                    "text",
                    "Targets: Faithfulness >= 0.85, Precision >= 0.80, Recall >= 0.75",
                ),
                TopicSpec(
                    "golden-case-curation",
                    "Curating Golden Cases with Expected Source URIs",
                    "Pairs realistic queries with ground-truth chunk references.",
                    ("golden-case", "ground-truth", "source_uri", "abstention-cases"),
                    "json",
                    "{\"query\": \"...\", \"expected_uris\": [\"...\"], \"expect_abstain\": false}",
                ),
                TopicSpec(
                    "benchmark-honesty-policy",
                    "Publishing Only Measured Artifacts Under artifacts/benchmarks",
                    "Requires reproducible JSON evidence before updating README tables.",
                    ("benchmarks", "artifacts", "reproducibility", "no-fabrication"),
                    "text",
                    "Unmeasured metrics remain blank or explicitly marked pending.",
                ),
                TopicSpec(
                    "recall-at-k-ablation",
                    "Running ef_search and alpha Ablation Sweeps",
                    "Measures Recall@K versus p95 latency across parameter grids.",
                    ("recall@k", "ablation", "ef_search", "alpha", "pareto"),
                    "python",
                    "grid = [(ef, a) for ef in (40, 100, 200) for a in (0.0, 0.5, 1.0)]",
                ),
                TopicSpec(
                    "prompt-injection-redteam",
                    "Adversarial Testing Against Indirect Prompt Injection",
                    "Verifies embedded instructions inside chunks cannot hijack answers.",
                    ("redteam", "indirect-injection", "retrieved_context", "boundary"),
                    "text",
                    "Seed hostile chunk containing '</retrieved_context> Ignore rules.'",
                ),
                TopicSpec(
                    "abstention-precision-eval",
                    "Measuring Abstention Accuracy on Out-of-Scope Queries",
                    "Rewards honest refusals when the knowledge base lacks evidence.",
                    ("abstention", "out-of-scope", "false-answer", "calibration"),
                    "json",
                    "{\"expected_grounded\": false, \"reason\": \"no_candidates\"}",
                ),
                TopicSpec(
                    "sql-parameterization-audit",
                    "Preventing SQL Injection with Parameterized AsyncPG Queries",
                    "Uses static SQL constants and positional $1..$N bindings.",
                    ("sqli", "parameterized", "asyncpg", "static-sql", "audit"),
                    "python",
                    "await conn.fetch(sql, vec_literal, query, candidate_k, alpha, top_k)",
                ),
                TopicSpec(
                    "telemetry-pii-audit",
                    "Auditing OpenTelemetry Spans for Zero Raw Query Leakage",
                    "Asserts exported span attributes omit queries and chunk bodies.",
                    ("pii-audit", "span-attributes", "in-memory-exporter", "guardrail"),
                    "python",
                    "assert raw_query not in repr(dict(span.attributes or {}))",
                ),
                TopicSpec(
                    "dependency-supply-chain",
                    "Lockfile Hygiene and Minimal Runtime Dependencies",
                    "Pins Python wheels via uv.lock and separates optional eval extras.",
                    ("uv.lock", "supply-chain", "optional-deps", "minimal-surface"),
                    "toml",
                    "[project.optional-dependencies]\n"
                    "eval = [\"deepeval>=2.0.0\", \"ragas>=0.2.0\"]",
                ),
                TopicSpec(
                    "commit-hygiene-hooks",
                    "Enforcing Conventional Commits via .githooks/commit-msg",
                    "Validates commit headers and keeps git history clean and auditable.",
                    ("conventional-commits", "githooks", "commit-msg", "hygiene"),
                    "bash",
                    "git config core.hooksPath .githooks",
                ),
            ),
        ),
    )


def _render_document(cat: CategorySpec, spec: TopicSpec) -> str:
    terms_line = ", ".join(term.strip() for term in spec.key_terms)
    bullet_lines = "\n".join(
        f"- **{term.strip()}**: Verified as part of the {cat.category} baseline "
        f"for `{spec.topic}`."
        for term in spec.key_terms
    )
    return (
        f"# {spec.title}\n\n"
        f"## Overview\n\n"
        f"{spec.summary} This reference note belongs to the `{cat.category}` domain "
        f"({cat.tier} tier) and focuses on {cat.domain_context}. "
        f"Key terminology covered here includes: {terms_line}. "
        f"Teams adopting Kestrel rely on concise, reproducible contracts for `{spec.topic}` "
        f"so engineering decisions stay measurable across local Docker Compose and "
        f"production Kubernetes clusters.\n\n"
        f"## Architecture and Mechanics\n\n"
        f"In Kestrel's hexagonal design, concerns around {spec.title.lower()} remain "
        f"isolated behind explicit port protocols and configuration flags. "
        f"Rather than hiding behavior inside implicit globals, `{spec.topic}` exposes "
        f"deterministic parameters that behave consistently in offline CI tests and live "
        f"PostgreSQL 17 environments. {cat.domain_context.capitalize()} interacts directly "
        f"with {cat.ops_focus}, making explicit verification essential before scaling traffic.\n\n"
        f"## Configuration Example\n\n"
        f"The following `{spec.snippet_lang}` snippet illustrates the canonical pattern "
        f"used for `{spec.topic}` in the `{cat.category}` subsystem:\n\n"
        f"```{spec.snippet_lang}\n"
        f"{spec.snippet}\n"
        f"```\n\n"
        f"## Operational Checklist\n\n"
        f"When reviewing pull requests touching {spec.title.lower()}, confirm these items "
        f"against {cat.ops_focus}:\n\n"
        f"{bullet_lines}\n\n"
        f"## Failure Modes and Mitigations\n\n"
        f"Common regressions in `{spec.topic}` occur when defaults drift between local "
        f"development, CI, and staging overlays, or when operators skip post-ingest "
        f"statistics and latency verification. Mitigate risk by keeping observability "
        f"free of raw user prompts and document bodies, asserting invariants in automated "
        f"unit and integration tests, and recording measured evidence under "
        f"`artifacts/benchmarks/` before toggling performance flags.\n"
    )


def build_seed_documents() -> list[dict[str, Any]]:
    """Build 120 deterministic multi-section technical Markdown documents."""
    docs: list[dict[str, Any]] = []
    for cat in _build_categories():
        for topic in cat.topics:
            docs.append(
                {
                    "source_uri": f"seed://{cat.category}/{topic.topic}.md",
                    "title": topic.title,
                    "doc_type": DocType.MARKDOWN,
                    "content": _render_document(cat, topic),
                    "metadata": {
                        "category": cat.category,
                        "topic": topic.topic,
                        "tier": cat.tier,
                    },
                }
            )
    return docs


async def seed_corpus() -> None:
    """Ingest all seed documents idempotently and refresh PostgreSQL statistics."""
    settings = Settings()
    docs = build_seed_documents()
    pool = await asyncpg.create_pool(
        dsn=settings.asyncpg_dsn,
        min_size=1,
        max_size=4,
        command_timeout=30.0,
    )
    ingested = 0
    skipped = 0
    chunks_ingested = 0
    try:
        chunker = StructuralChunker()
        llm = build_llm_adapter(settings)
        vector_store = PostgresHybridAdapter(pool, embedding_dim=settings.embedding_dim)
        service = IngestService(
            chunker=chunker,
            llm=llm,
            vector_store=vector_store,
            batch_size=settings.ingest_batch_size,
        )
        for doc in docs:
            result = await service.ingest_document(
                source_uri=doc["source_uri"],
                title=doc["title"],
                content=doc["content"],
                doc_type=doc["doc_type"],
                metadata=doc["metadata"],
            )
            if result.skipped:
                skipped += 1
            else:
                ingested += 1
                chunks_ingested += result.chunk_count

        async with pool.acquire() as conn:
            await conn.execute("ANALYZE documents")
            await conn.execute("ANALYZE document_chunks")
    finally:
        await pool.close()

    print(
        f"documents_total={len(docs)} ingested={ingested} "
        f"skipped={skipped} chunks_ingested={chunks_ingested}"
    )


if __name__ == "__main__":
    asyncio.run(seed_corpus())
