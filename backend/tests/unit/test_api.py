"""Unit tests for FastAPI liveness, metrics, and telemetry guardrails."""

from __future__ import annotations

import os

import httpx

from kestrel import __version__
from kestrel.adapters.telemetry import GENAI_CAPTURE_CONTENT_ENV
from kestrel.config import Settings
from kestrel.entrypoints.api_main import create_app


async def test_healthz_and_metrics() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://invalid:invalid@127.0.0.1:1/nonexistent",
        otel_exporter_otlp_endpoint="",
        otel_capture_message_content=False,
    )
    app = create_app(settings)

    assert os.environ.get(GENAI_CAPTURE_CONTENT_ENV) == "false"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        health = await client.get("/healthz")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "version": __version__}

        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        assert "kestrel_http_requests_total" in metrics.text
        assert "kestrel_retrieval_duration_seconds" in metrics.text


async def test_readyz_returns_503_when_db_unreachable() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://invalid:invalid@127.0.0.1:1/nonexistent",
        otel_exporter_otlp_endpoint="",
    )
    app = create_app(settings)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        ready = await client.get("/readyz")
        assert ready.status_code == 503
        assert ready.json()["status"] == "not_ready"


async def test_metrics_uses_route_template_for_path_params() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://invalid:invalid@127.0.0.1:1/nonexistent",
        otel_exporter_otlp_endpoint="",
        otel_capture_message_content=False,
    )
    app = create_app(settings)
    raw_id = "11111111-1111-1111-1111-111111111111"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/v1/documents/{raw_id}/chunks")
        assert response.status_code == 503

        metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        assert 'path="/v1/documents/{document_id}/chunks"' in metrics.text
        assert raw_id not in metrics.text
