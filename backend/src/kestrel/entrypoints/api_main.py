"""FastAPI HTTP entrypoint for Kestrel."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST

from kestrel import __version__
from kestrel.adapters.telemetry import configure_telemetry
from kestrel.config import Settings

logger = logging.getLogger(__name__)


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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    cfg = settings or Settings()
    tracer_provider, metrics = configure_telemetry(cfg)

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

    app = FastAPI(
        title="Kestrel API",
        version=__version__,
        description="Eval-first agentic RAG and MCP platform on PostgreSQL + pgvector.",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.tracer_provider = tracer_provider
    app.state.metrics = metrics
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
        metrics.http_requests_total.labels(
            method=request.method,
            path=request.url.path,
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
        pool = getattr(request.app.state, "db_pool", None)
        if pool is None:
            pool = await _init_db_pool(cfg)
            request.app.state.db_pool = pool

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

    @app.get("/metrics", tags=["observability"])
    async def get_metrics() -> Response:
        """Expose Prometheus metrics in text exposition format."""
        return Response(content=metrics.exposition(), media_type=CONTENT_TYPE_LATEST)

    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)
    return app


app = create_app()
