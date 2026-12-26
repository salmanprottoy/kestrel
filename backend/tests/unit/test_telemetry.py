"""Unit tests for OpenTelemetry configuration, metrics, and non-PII Postgres spans."""

from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import fastmcp
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kestrel.adapters import postgres_hybrid
from kestrel.adapters.postgres_hybrid import DEFAULT_EMBEDDING_DIM, PostgresHybridAdapter
from kestrel.adapters.telemetry import (
    FASTMCP_TELEMETRY_MODE_ENV,
    GENAI_CAPTURE_CONTENT_ENV,
    configure_telemetry,
    create_metrics_bundle,
    current_trace_id_hex,
)
from kestrel.config import Settings

_TRACE_ID_HEX_RE = re.compile(r"^[0-9a-f]{32}$")


class _FakeTransaction:
    async def __aenter__(self) -> _FakeTransaction:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeConnection:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self.executed: list[str] = []
        self.fetched: list[tuple[str, tuple[Any, ...]]] = []

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction()

    async def execute(self, sql: str) -> None:
        self.executed.append(sql)

    async def fetch(self, sql: str, *params: Any) -> list[dict[str, Any]]:
        self.fetched.append((sql, params))
        return self._rows


class _FakePool:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield self._conn


def test_metrics_bundle_exposes_agent_metrics() -> None:
    metrics = create_metrics_bundle()
    metrics.agent_runs_total.labels(grounded="true", degraded="false", transport="http").inc()
    metrics.agent_duration_seconds.observe(0.42)

    exposition = metrics.exposition().decode("utf-8")
    assert "kestrel_agent_runs_total" in exposition
    assert 'grounded="true"' in exposition
    assert 'degraded="false"' in exposition
    assert 'transport="http"' in exposition
    assert "kestrel_agent_duration_seconds" in exposition
    assert "kestrel_agent_duration_seconds_count 1.0" in exposition


def test_configure_telemetry_enforces_pii_guardrail_fastmcp_native_and_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(GENAI_CAPTURE_CONTENT_ENV, "true")
    monkeypatch.setenv(FASTMCP_TELEMETRY_MODE_ENV, "off")
    original_fastmcp_mode = fastmcp.settings.telemetry_mode
    fastmcp.settings.telemetry_mode = "off"
    try:
        settings = Settings(
            otel_service_name="kestrel-api",
            otel_exporter_otlp_endpoint="",
            otel_capture_message_content=False,
            fastmcp_telemetry_mode="native",
        )
        provider, metrics = configure_telemetry(
            settings,
            service_name_override="kestrel-mcp",
        )

        assert os.environ[GENAI_CAPTURE_CONTENT_ENV] == "false"
        assert os.environ[FASTMCP_TELEMETRY_MODE_ENV] == "native"
        assert fastmcp.settings.telemetry_mode == "native"
        assert provider.resource.attributes.get("service.name") == "kestrel-mcp"
        assert metrics.agent_runs_total is not None
        assert metrics.agent_duration_seconds is not None
    finally:
        fastmcp.settings.telemetry_mode = original_fastmcp_mode


def test_configure_telemetry_backward_compatible_default_service_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(GENAI_CAPTURE_CONTENT_ENV, raising=False)
    monkeypatch.delenv(FASTMCP_TELEMETRY_MODE_ENV, raising=False)
    original_fastmcp_mode = fastmcp.settings.telemetry_mode
    try:
        settings = Settings(
            otel_service_name="kestrel-api-custom",
            otel_exporter_otlp_endpoint="",
            otel_capture_message_content=False,
        )
        provider, _ = configure_telemetry(settings)

        assert os.environ[GENAI_CAPTURE_CONTENT_ENV] == "false"
        assert os.environ[FASTMCP_TELEMETRY_MODE_ENV] == "native"
        assert provider.resource.attributes.get("service.name") == "kestrel-api-custom"
    finally:
        fastmcp.settings.telemetry_mode = original_fastmcp_mode


def test_current_trace_id_hex() -> None:
    assert current_trace_id_hex() is None

    provider = TracerProvider()
    tracer = provider.get_tracer("test.trace_id")
    with tracer.start_as_current_span("active-span") as span:
        trace_id = current_trace_id_hex()
        assert trace_id is not None
        assert _TRACE_ID_HEX_RE.match(trace_id)
        assert trace_id == format(span.get_span_context().trace_id, "032x")

    assert current_trace_id_hex() is None


async def test_postgres_hybrid_search_emits_non_pii_span(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(postgres_hybrid, "_tracer", provider.get_tracer("test.postgres_hybrid"))

    canary_query = "CANARY_SECRET_QUERY_9f3c2a1b"
    canary_body = "CANARY_SENSITIVE_CHUNK_BODY_7d4e8f2a"
    canary_filter_val = "CANARY_TENANT_SECRET_5a1c"

    fake_rows = [
        {
            "chunk_id": 101,
            "document_id": uuid4(),
            "content": canary_body,
            "metadata": {"tenant": canary_filter_val},
            "rrf_score": 0.015,
            "semantic_score": 0.91,
            "lexical_score": 0.42,
        }
    ]
    conn = _FakeConnection(fake_rows)
    pool = _FakePool(conn)
    adapter = PostgresHybridAdapter(pool)  # type: ignore[arg-type]

    results = await adapter.hybrid_search(
        canary_query,
        [0.0] * DEFAULT_EMBEDDING_DIM,
        top_k=7,
        candidate_k=21,
        alpha=0.65,
        ef_search=120,
        metadata_filter={"tenant": canary_filter_val},
    )

    assert len(results) == 1
    assert results[0].content == canary_body

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    assert span.name == "kestrel.postgres.hybrid_search"

    attrs = dict(span.attributes or {})
    assert attrs == {
        "db.system": "postgresql",
        "db.operation.name": "SELECT",
        "kestrel.top_k": 7,
        "kestrel.candidate_k": 21,
        "kestrel.ef_search": 120,
        "kestrel.alpha": 0.65,
        "kestrel.has_filter": True,
        "kestrel.row_count": 1,
    }

    serialized_attrs = repr(attrs)
    serialized_events = repr([(e.name, dict(e.attributes or {})) for e in span.events])
    for canary in (canary_query, canary_body, canary_filter_val):
        assert canary not in serialized_attrs
        assert canary not in serialized_events


async def test_postgres_hybrid_search_unfiltered_span_has_filter_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(postgres_hybrid, "_tracer", provider.get_tracer("test.postgres_hybrid"))

    conn = _FakeConnection([])
    pool = _FakePool(conn)
    adapter = PostgresHybridAdapter(pool)  # type: ignore[arg-type]

    results = await adapter.hybrid_search(
        "benign query",
        [0.0] * DEFAULT_EMBEDDING_DIM,
        top_k=5,
        candidate_k=10,
        alpha=0.5,
        ef_search=64,
    )

    assert results == []
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs["kestrel.has_filter"] is False
    assert attrs["kestrel.row_count"] == 0
