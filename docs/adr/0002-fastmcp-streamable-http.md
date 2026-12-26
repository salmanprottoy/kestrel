# ADR-0002: FastMCP Streamable HTTP Alongside FastAPI

**Status:** accepted

## Context

Open-source agent hosts, coding IDEs, and CLIs integrate natively via the Model Context Protocol (MCP) and expect distributed tracing across JSON-RPC calls, while the web console and batch ingestion workflows use standard REST/SSE endpoints.

## Considered Options

1. Expose REST endpoints only and maintain separate client SDK wrappers.
2. Dual-expose application use cases through FastAPI (REST/SSE) and **FastMCP Streamable HTTP** (`:8001/mcp`) with native OpenTelemetry GenAI semantic conventions.

## Decision

Expose core retrieval and agent tools (`kestrel_status`, `search_knowledge_base`, `inspect_document_chunks`, `ask_grounded_agent`) via FastMCP Streamable HTTP (`backend/src/kestrel/entrypoints/mcp_main.py`) with `FASTMCP_TELEMETRY_MODE=native` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` enforced by default.

## Measured Evidence

Archived in [`artifacts/benchmarks/m2_trace_proof.json`](../../artifacts/benchmarks/m2_trace_proof.json):

- **FastMCP unified trace (`debb6fd32d30e75bb1b3f76446ec24b8`):** `tools/call ask_grounded_agent` emits `gen_ai.operation.name=execute_tool`, `gen_ai.tool.name=ask_grounded_agent`, `mcp.method.name=tools/call`, and `mcp.protocol.version=2026-07-28`, propagating directly into `kestrel.agent.run`, `kestrel.agent.retrieve`, `kestrel.agent.reformulate`, `kestrel.agent.generate`, `kestrel.hybrid_search`, and `kestrel.postgres.hybrid_search`.
- **PII suppression audit:** `22` Jaeger traces scanned across span tags, log fields, and process tags for 3 canary tokens and 3 cited chunk-excerpt prefixes -> **`pii_leak_count=0`**.

## Consequences

- **Gained:** Standards-compliant MCP interoperability and unified OpenTelemetry GenAI distributed traces spanning MCP/HTTP -> LangGraph -> PostgreSQL without raw prompt leakage.
- **Given up:** Shared Pydantic request/response contracts must stay synchronized across both FastAPI and FastMCP entrypoints.
