"""FastAPI HTTP entrypoint for Kestrel."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import asyncpg
import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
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

_DEFAULT_ARTIFACTS_DIR = Path(__file__).resolve().parents[4] / "artifacts" / "benchmarks"
_EVAL_ARTIFACT_FILES: tuple[tuple[str, str], ...] = (
    ("ablation", "ablation.json"),
    ("pgvector_plan", "pgvector_plan.json"),
    ("ragas_sweep", "ragas_sweep.json"),
    ("trace_proof", "m2_trace_proof.json"),
)
_ALLOWED_TRACE_SERVICES: tuple[str, ...] = ("kestrel-api", "kestrel-mcp")
_SAFE_TRACE_ATTRIBUTES = frozenset(
    {
        "db.system",
        "db.operation.name",
        "http.method",
        "http.route",
        "http.status_code",
        "gen_ai.operation.name",
        "gen_ai.tool.name",
        "mcp.method.name",
        "mcp.protocol.version",
        "fastmcp.server.name",
        "fastmcp.component.type",
    }
)
_SAFE_KESTREL_REASON_KEYS = frozenset(
    {
        "kestrel.abstention_reason",
        "kestrel.reason",
        "kestrel.transport",
    }
)


class EvalsSummaryResponse(BaseModel):
    """Read-only summary of archived benchmark JSON artifacts."""

    available: bool
    artifacts_dir: str
    ablation: dict[str, Any] | None = None
    pgvector_plan: dict[str, Any] | None = None
    ragas_sweep: dict[str, Any] | None = None
    trace_proof: dict[str, Any] | None = None


class NormalizedSpan(BaseModel):
    """PII-safe normalized Jaeger span."""

    span_id: str
    parent_span_id: str | None = None
    operation_name: str
    service_name: str
    start_time_offset_ms: float
    duration_ms: float
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)


class TraceSummary(BaseModel):
    """PII-safe normalized Jaeger trace summary."""

    trace_id: str
    service_name: str
    root_operation: str
    start_time_unix_ms: float
    duration_ms: float
    span_count: int
    spans: list[NormalizedSpan] = Field(default_factory=list)


class RecentTracesResponse(BaseModel):
    """Response payload for recent Jaeger traces."""

    jaeger_available: bool
    jaeger_url: str
    traces: list[TraceSummary] = Field(default_factory=list)
    error: str | None = None


def _resolve_artifacts_dir(configured_dir: str) -> Path:
    """Resolve the configured benchmark artifacts directory or repo default."""
    cleaned = configured_dir.strip()
    if cleaned:
        return Path(cleaned)
    return _DEFAULT_ARTIFACTS_DIR


def _load_artifact_json(path: Path) -> dict[str, Any] | None:
    """Read a JSON object artifact from disk, returning None if missing or invalid."""
    try:
        raw = path.read_text(encoding="utf-8")
        parsed: Any = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


def _is_safe_trace_attribute(key: str, value: Any) -> bool:
    """Allowlist PII-safe OpenTelemetry, GenAI, MCP, and kestrel.* span attributes."""
    if isinstance(value, bool):
        return key in _SAFE_TRACE_ATTRIBUTES or key.startswith("kestrel.")
    if key in _SAFE_TRACE_ATTRIBUTES:
        return isinstance(value, (str, int, float))
    if key.startswith("kestrel."):
        if isinstance(value, (int, float)):
            return True
        if isinstance(value, str):
            return key in _SAFE_KESTREL_REASON_KEYS or key.endswith("_reason")
    return False


def _extract_safe_attributes(raw_tags: Any) -> dict[str, str | int | float | bool]:
    """Extract only allowlisted PII-safe tags from a Jaeger span."""
    if not isinstance(raw_tags, list):
        return {}
    safe: dict[str, str | int | float | bool] = {}
    for tag in raw_tags:
        if not isinstance(tag, dict):
            continue
        key = tag.get("key")
        value = tag.get("value")
        if (
            isinstance(key, str)
            and isinstance(value, (str, int, float, bool))
            and _is_safe_trace_attribute(key, value)
        ):
            safe[key] = value
    return safe


def _extract_parent_span_id(raw_span: dict[str, Any]) -> str | None:
    """Return the CHILD_OF parent span ID if present on a Jaeger span."""
    refs = raw_span.get("references")
    if not isinstance(refs, list):
        return None
    for ref in refs:
        if isinstance(ref, dict) and ref.get("refType") == "CHILD_OF":
            span_id = ref.get("spanID")
            if isinstance(span_id, str) and span_id:
                return span_id
    return None


def _normalize_jaeger_trace(
    raw_trace: Any,
    *,
    fallback_service: str,
) -> TraceSummary | None:
    """Normalize a raw Jaeger trace payload into a PII-safe TraceSummary."""
    if not isinstance(raw_trace, dict):
        return None
    trace_id = raw_trace.get("traceID")
    raw_spans = raw_trace.get("spans")
    if not isinstance(trace_id, str) or not trace_id or not isinstance(raw_spans, list):
        return None

    raw_processes = raw_trace.get("processes")
    service_by_pid: dict[str, str] = {}
    if isinstance(raw_processes, dict):
        for pid, proc in raw_processes.items():
            if isinstance(pid, str) and isinstance(proc, dict):
                svc_name = proc.get("serviceName")
                if isinstance(svc_name, str) and svc_name:
                    service_by_pid[pid] = svc_name

    parsed_spans: list[tuple[float, float, NormalizedSpan]] = []
    for raw_span in raw_spans:
        if not isinstance(raw_span, dict):
            continue
        span_id = raw_span.get("spanID")
        operation_name = raw_span.get("operationName")
        start_us = raw_span.get("startTime")
        duration_us = raw_span.get("duration")
        if (
            not isinstance(span_id, str)
            or not span_id
            or not isinstance(operation_name, str)
            or not isinstance(start_us, (int, float))
            or isinstance(start_us, bool)
            or not isinstance(duration_us, (int, float))
            or isinstance(duration_us, bool)
        ):
            continue
        pid = raw_span.get("processID")
        service_name = (
            service_by_pid.get(pid, fallback_service) if isinstance(pid, str) else fallback_service
        )
        parsed_spans.append(
            (
                float(start_us),
                float(duration_us),
                NormalizedSpan(
                    span_id=span_id,
                    parent_span_id=_extract_parent_span_id(raw_span),
                    operation_name=operation_name,
                    service_name=service_name,
                    start_time_offset_ms=0.0,
                    duration_ms=round(float(duration_us) / 1000.0, 3),
                    attributes=_extract_safe_attributes(raw_span.get("tags")),
                ),
            )
        )

    if not parsed_spans:
        return None

    trace_start_us = min(start_us for start_us, _, _ in parsed_spans)
    trace_end_us = max(start_us + duration_us for start_us, duration_us, _ in parsed_spans)

    spans: list[NormalizedSpan] = []
    for start_us, _, span in parsed_spans:
        offset_ms = round((start_us - trace_start_us) / 1000.0, 3)
        spans.append(span.model_copy(update={"start_time_offset_ms": offset_ms}))

    spans.sort(key=lambda item: (item.start_time_offset_ms, item.span_id))
    span_ids = {item.span_id for item in spans}
    root_span = next(
        (
            item
            for item in spans
            if item.parent_span_id is None or item.parent_span_id not in span_ids
        ),
        spans[0],
    )

    return TraceSummary(
        trace_id=trace_id,
        service_name=root_span.service_name,
        root_operation=root_span.operation_name,
        start_time_unix_ms=round(trace_start_us / 1000.0, 3),
        duration_ms=round((trace_end_us - trace_start_us) / 1000.0, 3),
        span_count=len(spans),
        spans=spans,
    )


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

    @app.get("/v1/evals/summary", response_model=EvalsSummaryResponse, tags=["evals"])
    async def get_evals_summary() -> EvalsSummaryResponse:
        """Return archived benchmark JSON summaries without fabricating missing metrics."""
        artifacts_path = _resolve_artifacts_dir(cfg.artifacts_dir)
        loaded: dict[str, dict[str, Any] | None] = {}
        for field_name, filename in _EVAL_ARTIFACT_FILES:
            loaded[field_name] = (
                _load_artifact_json(artifacts_path / filename) if artifacts_path.is_dir() else None
            )
        return EvalsSummaryResponse(
            available=any(value is not None for value in loaded.values()),
            artifacts_dir=str(artifacts_path),
            ablation=loaded["ablation"],
            pgvector_plan=loaded["pgvector_plan"],
            ragas_sweep=loaded["ragas_sweep"],
            trace_proof=loaded["trace_proof"],
        )

    @app.get("/v1/traces/recent", response_model=RecentTracesResponse, tags=["observability"])
    async def get_recent_traces(
        service: Literal["kestrel-api", "kestrel-mcp"] | None = None,
        limit: int = Query(default=20, ge=1, le=50),
    ) -> RecentTracesResponse:
        """Fetch recent traces from Jaeger and normalize them to PII-safe summaries."""
        jaeger_url = cfg.jaeger_query_url.strip().rstrip("/")
        if not jaeger_url:
            return RecentTracesResponse(
                jaeger_available=False,
                jaeger_url=jaeger_url,
                traces=[],
                error="jaeger_unreachable",
            )

        services = (service,) if service is not None else _ALLOWED_TRACE_SERVICES
        traces_by_id: dict[str, TraceSummary] = {}
        any_success = False

        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                for svc in services:
                    try:
                        resp = await client.get(
                            f"{jaeger_url}/api/traces",
                            params={"service": svc, "limit": limit},
                        )
                        if resp.status_code != 200:
                            logger.warning(
                                "Jaeger returned HTTP %s for service %s",
                                resp.status_code,
                                svc,
                            )
                            continue
                        body: Any = resp.json()
                    except (httpx.HTTPError, OSError, ValueError) as exc:
                        logger.warning(
                            "Jaeger trace fetch failed for %s: %s",
                            svc,
                            type(exc).__name__,
                        )
                        continue

                    if not isinstance(body, dict):
                        continue
                    any_success = True
                    raw_data = body.get("data")
                    if not isinstance(raw_data, list):
                        continue
                    for raw_trace in raw_data:
                        normalized = _normalize_jaeger_trace(raw_trace, fallback_service=svc)
                        if normalized is None:
                            continue
                        existing = traces_by_id.get(normalized.trace_id)
                        if existing is None or normalized.span_count > existing.span_count:
                            traces_by_id[normalized.trace_id] = normalized
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("Jaeger client initialization failed: %s", type(exc).__name__)
            return RecentTracesResponse(
                jaeger_available=False,
                jaeger_url=jaeger_url,
                traces=[],
                error="jaeger_unreachable",
            )

        if not any_success:
            return RecentTracesResponse(
                jaeger_available=False,
                jaeger_url=jaeger_url,
                traces=[],
                error="jaeger_unreachable",
            )

        ordered = sorted(
            traces_by_id.values(),
            key=lambda item: item.start_time_unix_ms,
            reverse=True,
        )[:limit]
        return RecentTracesResponse(
            jaeger_available=True,
            jaeger_url=jaeger_url,
            traces=ordered,
            error=None,
        )

    @app.get("/metrics", tags=["observability"])
    async def get_metrics() -> Response:
        """Expose Prometheus metrics in text exposition format."""
        return Response(content=metrics.exposition(), media_type=CONTENT_TYPE_LATEST)

    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)
    return app


app = create_app()
