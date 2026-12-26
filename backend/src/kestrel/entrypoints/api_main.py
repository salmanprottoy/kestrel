"""FastAPI HTTP entrypoint for Kestrel."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import asyncpg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST
from pydantic import BaseModel, Field

from kestrel import __version__
from kestrel.adapters.chunker import StructuralChunker
from kestrel.adapters.llm_provider import build_llm_adapter
from kestrel.adapters.postgres_hybrid import PostgresHybridAdapter
from kestrel.adapters.reranker import build_reranker
from kestrel.adapters.telemetry import configure_telemetry
from kestrel.application.agent_workflow import AgentWorkflow
from kestrel.application.hybrid_query_service import HybridQueryService, SearchResult
from kestrel.application.ingest_service import IngestResult, IngestService
from kestrel.config import Settings
from kestrel.domain.models import Chunk, DocType

logger = logging.getLogger(__name__)


class IngestRequest(BaseModel):
    """HTTP payload for idempotent document ingestion."""

    source_uri: str = Field(min_length=1)
    title: str = Field(min_length=1)
    content: str
    doc_type: DocType = DocType.MARKDOWN
    metadata: dict[str, Any] = Field(default_factory=dict)


class SearchRequest(BaseModel):
    """HTTP payload for hybrid semantic + lexical RRF search."""

    query: str = Field(min_length=1)
    top_k: int = Field(default=5, ge=1)
    candidate_k: int | None = Field(default=None, ge=1)
    alpha: float | None = Field(default=None, ge=0.0, le=1.0)
    ef_search: int | None = Field(default=None, ge=1, le=1000)
    metadata_filter: dict[str, Any] | None = None


class QueryRequest(BaseModel):
    """HTTP payload for grounded agent query execution (JSON or SSE)."""

    question: str = Field(min_length=1)
    metadata_filter: dict[str, Any] | None = None
    stream: bool = False


async def _init_db_pool(settings: Settings) -> Any:
    try:
        pool = await asyncpg.create_pool(
            dsn=settings.asyncpg_dsn,
            min_size=1,
            max_size=10,
            command_timeout=5.0,
        )
        return pool
    except Exception as exc:
        logger.warning("PostgreSQL pool initialization deferred (DB unreachable): %s", exc)
        return None


async def _ensure_db_pool(request: Request, settings: Settings) -> Any:
    pool = getattr(request.app.state, "db_pool", None)
    if pool is None:
        pool = await _init_db_pool(settings)
        request.app.state.db_pool = pool
    return pool


async def _get_db_pool(request: Request, settings: Settings) -> Any:
    pool = await _ensure_db_pool(request, settings)
    if pool is None:
        raise HTTPException(
            status_code=503,
            detail={"status": "unavailable", "reason": "database_unreachable"},
        )
    return pool


def _build_agent_workflow(request: Request, cfg: Settings, pool: Any) -> AgentWorkflow:
    """Wire AgentWorkflow against app state adapters and configured thresholds."""
    vector_store = PostgresHybridAdapter(pool, embedding_dim=cfg.embedding_dim)
    tracer_provider = request.app.state.tracer_provider
    metrics = request.app.state.metrics
    query_service = HybridQueryService(
        llm=request.app.state.llm,
        vector_store=vector_store,
        metrics=metrics,
        tracer=tracer_provider.get_tracer("kestrel.application.hybrid_query"),
        default_ef_search=cfg.ef_search_default,
        default_alpha=cfg.rrf_alpha_default,
    )
    return AgentWorkflow(
        query_service=query_service,
        llm=request.app.state.llm,
        reranker=request.app.state.reranker,
        enable_reranker=cfg.enable_reranker,
        metrics=metrics,
        tracer=tracer_provider.get_tracer("kestrel.application.agent_workflow"),
        max_attempts=cfg.agent_max_attempts,
        min_candidates=cfg.agent_min_candidates,
        min_mean_rrf=cfg.agent_min_mean_rrf,
        rerank_top_k=cfg.agent_rerank_top_k,
        rerank_score_threshold=cfg.agent_rerank_score_threshold,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    cfg = settings or Settings()
    tracer_provider, metrics = configure_telemetry(cfg)
    llm = build_llm_adapter(cfg)
    reranker = build_reranker(cfg)
    chunker = StructuralChunker()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = await _init_db_pool(cfg)
        app.state.db_pool = pool
        try:
            yield
        finally:
            active_pool = getattr(app.state, "db_pool", None)
            if active_pool is not None:
                await active_pool.close()
            app.state.db_pool = None
            if callable(getattr(app.state.llm, "aclose", None)):
                await app.state.llm.aclose()

    app = FastAPI(
        title="Kestrel API",
        version=__version__,
        description="Eval-first agentic RAG and MCP platform on PostgreSQL + pgvector.",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.tracer_provider = tracer_provider
    app.state.metrics = metrics
    app.state.llm = llm
    app.state.reranker = reranker
    app.state.chunker = chunker
    app.state.db_pool = None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def record_metrics(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        route = request.scope.get("route")
        route_path = getattr(route, "path", None)
        path = (
            route_path
            if route is not None and isinstance(route_path, str)
            else request.url.path
        )
        metrics.http_requests_total.labels(
            method=request.method,
            path=path,
            status=str(response.status_code),
        ).inc()
        return response

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        """Liveness probe: returns ok independently of database availability."""
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", tags=["health"])
    async def readyz(request: Request) -> JSONResponse:
        """Readiness probe: checks PostgreSQL connectivity and pgvector extension."""
        pool = await _ensure_db_pool(request, cfg)

        if pool is None:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "reason": "database_unreachable"},
            )

        try:
            async with pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
                ext_version: Any = await conn.fetchval(
                    "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
                )
        except Exception as exc:
            logger.warning("Readiness check failed: %s", exc)
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "reason": "database_error"},
            )

        if not ext_version:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "reason": "pgvector_extension_missing"},
            )

        return JSONResponse(
            status_code=200,
            content={"status": "ready", "pgvector_version": str(ext_version)},
        )

    @app.post("/v1/ingest", response_model=IngestResult, tags=["ingestion"])
    async def ingest_document(payload: IngestRequest, request: Request) -> IngestResult:
        """Idempotently ingest a document into PostgreSQL + pgvector."""
        pool = await _get_db_pool(request, cfg)
        vector_store = PostgresHybridAdapter(pool, embedding_dim=cfg.embedding_dim)
        service = IngestService(
            chunker=request.app.state.chunker,
            llm=request.app.state.llm,
            vector_store=vector_store,
            batch_size=cfg.ingest_batch_size,
        )
        try:
            return await service.ingest_document(
                source_uri=payload.source_uri,
                title=payload.title,
                content=payload.content,
                doc_type=payload.doc_type,
                metadata=payload.metadata,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (asyncpg.PostgresError, OSError) as exc:
            logger.warning("Ingestion database failure: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"status": "unavailable", "reason": "database_error"},
            ) from exc

    @app.post("/v1/search", response_model=SearchResult, tags=["retrieval"])
    async def search_knowledge_base(payload: SearchRequest, request: Request) -> SearchResult:
        """Run hybrid semantic + lexical RRF retrieval against the knowledge base."""
        pool = await _get_db_pool(request, cfg)
        vector_store = PostgresHybridAdapter(pool, embedding_dim=cfg.embedding_dim)
        service = HybridQueryService(
            llm=request.app.state.llm,
            vector_store=vector_store,
            metrics=metrics,
            tracer=tracer_provider.get_tracer("kestrel.application.hybrid_query"),
            default_ef_search=cfg.ef_search_default,
            default_alpha=cfg.rrf_alpha_default,
        )
        try:
            return await service.search(
                payload.query,
                top_k=payload.top_k,
                candidate_k=payload.candidate_k,
                alpha=payload.alpha,
                ef_search=payload.ef_search,
                metadata_filter=payload.metadata_filter,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (asyncpg.PostgresError, OSError) as exc:
            logger.warning("Search database failure: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"status": "unavailable", "reason": "database_error"},
            ) from exc

    @app.post("/v1/query", response_model=None, tags=["agent"])
    async def query_grounded_agent(payload: QueryRequest, request: Request) -> Response:
        """Run corrective LangGraph RAG agent returning JSON or SSE event stream."""
        if not payload.question.strip():
            raise HTTPException(status_code=422, detail="Question must not be empty.")

        pool = await _get_db_pool(request, cfg)
        workflow = _build_agent_workflow(request, cfg, pool)

        if payload.stream:

            async def event_stream() -> AsyncIterator[str]:
                try:
                    async for event_name, data in workflow.stream_events(
                        payload.question,
                        metadata_filter=payload.metadata_filter,
                        transport="sse",
                    ):
                        yield f"event: {event_name}\ndata: {json.dumps(data)}\n\n"
                except (asyncpg.PostgresError, OSError) as exc:
                    logger.warning("Query stream database failure: %s", type(exc).__name__)
                    error_payload = json.dumps({"reason": "database_error"})
                    yield f"event: error\ndata: {error_payload}\n\n"

            return StreamingResponse(
                event_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                },
            )

        try:
            result = await workflow.run(
                payload.question,
                metadata_filter=payload.metadata_filter,
                transport="http",
            )
            return JSONResponse(status_code=200, content=result.model_dump(mode="json"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (asyncpg.PostgresError, OSError) as exc:
            logger.warning("Query database failure: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"status": "unavailable", "reason": "database_error"},
            ) from exc

    @app.get("/v1/documents/{document_id}/chunks", response_model=list[Chunk], tags=["documents"])
    async def list_document_chunks(document_id: UUID, request: Request) -> list[Chunk]:
        """Return all persisted chunks for a document ordered by chunk_index."""
        pool = await _get_db_pool(request, cfg)
        vector_store = PostgresHybridAdapter(pool, embedding_dim=cfg.embedding_dim)
        try:
            return await vector_store.get_document_chunks(document_id)
        except (asyncpg.PostgresError, OSError) as exc:
            logger.warning("Document chunks database failure: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"status": "unavailable", "reason": "database_error"},
            ) from exc

    @app.get("/metrics", tags=["observability"])
    async def get_metrics() -> Response:
        """Expose Prometheus metrics in text exposition format."""
        return Response(content=metrics.exposition(), media_type=CONTENT_TYPE_LATEST)

    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)
    return app


app = create_app()
