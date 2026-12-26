"""FastMCP Streamable HTTP entrypoint for Kestrel.

Run over Streamable HTTP with::

    uv run python -m kestrel.entrypoints.mcp_main
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import asyncpg
from fastmcp import FastMCP
from opentelemetry import trace

from kestrel import __version__
from kestrel.adapters.llm_provider import build_llm_adapter
from kestrel.adapters.postgres_hybrid import PostgresHybridAdapter
from kestrel.adapters.reranker import build_reranker
from kestrel.adapters.telemetry import configure_telemetry
from kestrel.application.agent_workflow import AgentWorkflow
from kestrel.application.hybrid_query_service import HybridQueryService
from kestrel.config import Settings

PoolProvider = Callable[[], Awaitable[Any]]


def create_mcp_server(
    settings: Settings | None = None,
    *,
    pool_provider: PoolProvider | None = None,
) -> FastMCP:
    """Create and configure a FastMCP server exposing Kestrel RAG tools."""
    cfg = settings or Settings()
    # Guarantees FASTMCP_TELEMETRY_MODE=native and
    # OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false while keeping
    # any already-registered global TracerProvider intact.
    _, metrics = configure_telemetry(cfg, service_name_override="kestrel-mcp")
    llm = build_llm_adapter(cfg)
    reranker = build_reranker(cfg)

    pool_lock = asyncio.Lock()
    state: dict[str, Any] = {"pool": None}

    async def _get_pool() -> Any:
        if pool_provider is not None:
            return await pool_provider()
        if state["pool"] is not None:
            return state["pool"]
        async with pool_lock:
            if state["pool"] is None:
                state["pool"] = await asyncpg.create_pool(
                    dsn=cfg.asyncpg_dsn,
                    min_size=1,
                    max_size=10,
                    command_timeout=5.0,
                )
            return state["pool"]

    def _build_query_service(pool: Any) -> HybridQueryService:
        # Resolve tracers from the global provider so FastMCP native spans and
        # Kestrel retrieval/agent spans share the same distributed trace context.
        vector_store = PostgresHybridAdapter(pool, embedding_dim=cfg.embedding_dim)
        return HybridQueryService(
            llm=llm,
            vector_store=vector_store,
            metrics=metrics,
            tracer=trace.get_tracer("kestrel.application.hybrid_query"),
            default_ef_search=cfg.ef_search_default,
            default_alpha=cfg.rrf_alpha_default,
        )

    def _build_workflow(pool: Any) -> AgentWorkflow:
        query_service = _build_query_service(pool)
        return AgentWorkflow(
            query_service=query_service,
            llm=llm,
            reranker=reranker,
            enable_reranker=cfg.enable_reranker,
            metrics=metrics,
            tracer=trace.get_tracer("kestrel.application.agent_workflow"),
            max_attempts=cfg.agent_max_attempts,
            min_candidates=cfg.agent_min_candidates,
            min_mean_rrf=cfg.agent_min_mean_rrf,
            rerank_top_k=cfg.agent_rerank_top_k,
            rerank_score_threshold=cfg.agent_rerank_score_threshold,
        )

    @asynccontextmanager
    async def _server_lifespan(_server: FastMCP) -> AsyncIterator[None]:
        try:
            yield
        finally:
            async with pool_lock:
                active_pool = state["pool"]
                state["pool"] = None
            if active_pool is not None and pool_provider is None:
                await active_pool.close()
            aclose = getattr(llm, "aclose", None)
            if callable(aclose):
                await aclose()

    server = FastMCP("kestrel", version=__version__, lifespan=_server_lifespan)

    @server.tool()
    async def kestrel_status() -> dict[str, str]:
        """Return service name, version, and active milestone status."""
        return {
            "service": "kestrel",
            "version": __version__,
            "status": "ok",
            "milestone": "M2",
        }

    @server.tool()
    async def search_knowledge_base(
        query: str,
        top_k: int = 5,
        doc_type: str | None = None,
    ) -> dict[str, Any]:
        """Run hybrid semantic+BM25 RRF search over indexed technical docs with citations.

        When ``doc_type`` is provided, filters chunk metadata with
        ``metadata @> {"doc_type": doc_type}``.
        """
        if not query.strip():
            raise ValueError("query must not be empty.")
        if isinstance(top_k, bool) or top_k < 1:
            raise ValueError("top_k must be >= 1.")

        metadata_filter = {"doc_type": doc_type} if doc_type else None
        pool = await _get_pool()
        service = _build_query_service(pool)
        result = await service.search(
            query,
            top_k=top_k,
            metadata_filter=metadata_filter,
        )
        return result.model_dump(mode="json")

    @server.tool()
    async def inspect_document_chunks(document_id: str) -> dict[str, Any]:
        """Return ordered chunks stored for a document UUID."""
        try:
            doc_uuid = UUID(document_id)
        except ValueError as exc:
            raise ValueError(f"Invalid document_id UUID: {document_id!r}") from exc

        pool = await _get_pool()
        vector_store = PostgresHybridAdapter(pool, embedding_dim=cfg.embedding_dim)
        chunks = await vector_store.get_document_chunks(doc_uuid)
        return {
            "document_id": str(doc_uuid),
            "chunk_count": len(chunks),
            "chunks": [chunk.model_dump(mode="json") for chunk in chunks],
        }

    @server.tool()
    async def ask_grounded_agent(
        question: str,
        metadata_filter: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute corrective LangGraph RAG returning answer, citations, and abstention."""
        if not question.strip():
            raise ValueError("question must not be empty.")

        pool = await _get_pool()
        workflow = _build_workflow(pool)
        result = await workflow.run(
            question,
            metadata_filter=metadata_filter,
            transport="mcp",
        )
        return {
            **result.response.model_dump(mode="json"),
            "trace_id": result.trace_id,
            "duration_ms": result.duration_ms,
            "candidates_considered": result.candidates_considered,
            "steps": [step.model_dump(mode="json") for step in result.steps],
        }

    return server


mcp = create_mcp_server()


def main() -> None:
    """Run the Kestrel MCP server over Streamable HTTP."""
    cfg = Settings()
    configure_telemetry(cfg, service_name_override="kestrel-mcp")
    host = os.environ.get("MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("MCP_PORT", "8001"))
    mcp.run(transport="streamable-http", host=host, port=port)


if __name__ == "__main__":
    main()
