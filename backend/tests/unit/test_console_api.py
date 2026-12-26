"""Unit tests for read-only console API endpoints (/v1/evals/summary, /v1/traces/recent)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from kestrel.config import Settings
from kestrel.entrypoints import api_main
from kestrel.entrypoints.api_main import create_app


def _make_settings(
    *,
    artifacts_dir: str = "",
    jaeger_query_url: str = "http://jaeger.test:16686",
) -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://invalid:invalid@127.0.0.1:1/nonexistent",
        otel_exporter_otlp_endpoint="",
        otel_capture_message_content=False,
        llm_provider="deterministic",
        artifacts_dir=artifacts_dir,
        jaeger_query_url=jaeger_query_url,
    )


def _sample_jaeger_trace(
    trace_id: str,
    service_name: str,
    base_start_us: int,
    *,
    include_canary: bool = True,
) -> dict[str, Any]:
    root_tags: list[dict[str, Any]] = [
        {"key": "http.method", "type": "string", "value": "POST"},
        {"key": "http.route", "type": "string", "value": "/v1/query"},
        {"key": "http.status_code", "type": "int64", "value": 200},
        {"key": "gen_ai.operation.name", "type": "string", "value": "execute_tool"},
        {"key": "gen_ai.tool.name", "type": "string", "value": "ask_grounded_agent"},
        {"key": "mcp.method.name", "type": "string", "value": "tools/call"},
        {"key": "mcp.protocol.version", "type": "string", "value": "2026-07-28"},
        {"key": "fastmcp.server.name", "type": "string", "value": "kestrel"},
        {"key": "fastmcp.component.type", "type": "string", "value": "tool"},
        {"key": "kestrel.attempts", "type": "int64", "value": 2},
        {"key": "kestrel.grounded", "type": "bool", "value": True},
        {"key": "kestrel.mean_rrf", "type": "float64", "value": 0.0195},
        {"key": "kestrel.abstention_reason", "type": "string", "value": "below_confidence_floor"},
        {"key": "kestrel.transport", "type": "string", "value": "http"},
    ]
    child_tags: list[dict[str, Any]] = [
        {"key": "db.system", "type": "string", "value": "postgresql"},
        {"key": "db.operation.name", "type": "string", "value": "SELECT"},
        {"key": "kestrel.row_count", "type": "int64", "value": 5},
        {"key": "kestrel.has_filter", "type": "bool", "value": False},
    ]
    if include_canary:
        root_tags.extend(
            [
                {"key": "secret.user_prompt", "type": "string", "value": "CANARY_LEAK"},
                {"key": "kestrel.user_prompt", "type": "string", "value": "CANARY_KESTREL_STR"},
                {"key": "http.request.body", "type": "string", "value": "CANARY_BODY"},
            ]
        )
        child_tags.append({"key": "db.statement", "type": "string", "value": "CANARY_SQL"})

    return {
        "traceID": trace_id,
        "processes": {
            "p1": {
                "serviceName": service_name,
                "tags": [{"key": "process.secret", "type": "string", "value": "CANARY_PROC"}],
            }
        },
        "spans": [
            # Intentionally emit child before root to verify offset sorting.
            {
                "traceID": trace_id,
                "spanID": f"{trace_id}-child",
                "operationName": "kestrel.postgres.hybrid_search",
                "references": [
                    {"refType": "CHILD_OF", "traceID": trace_id, "spanID": f"{trace_id}-root"}
                ],
                "startTime": base_start_us + 2_500,
                "duration": 4_000,
                "tags": child_tags,
                "logs": [
                    {
                        "timestamp": base_start_us + 3_000,
                        "fields": [{"key": "event", "type": "string", "value": "CANARY_LOG"}],
                    }
                ],
                "processID": "p1",
            },
            {
                "traceID": trace_id,
                "spanID": f"{trace_id}-root",
                "operationName": "POST /v1/query",
                "references": [],
                "startTime": base_start_us,
                "duration": 10_000,
                "tags": root_tags,
                "logs": [],
                "processID": "p1",
            },
        ],
    }


def _patch_jaeger_client(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
) -> None:
    real_async_client = httpx.AsyncClient

    class _MockedAsyncClient(real_async_client):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            # Preserve ASGITransport calls when tests hit the FastAPI app directly.
            if "transport" not in kwargs:
                kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(api_main.httpx, "AsyncClient", _MockedAsyncClient)


async def test_evals_summary_reads_present_and_handles_missing_artifacts(tmp_path: Path) -> None:
    ablation = {"total_cases": 54, "profiles": {"hybrid_rrf": {"faithfulness": 0.88}}}
    pgvector_plan = {"pgvector_version": "1.0.0"}
    (tmp_path / "ablation.json").write_text(json.dumps(ablation), encoding="utf-8")
    (tmp_path / "pgvector_plan.json").write_text(json.dumps(pgvector_plan), encoding="utf-8")
    (tmp_path / "ragas_sweep.json").write_text("{not valid json", encoding="utf-8")
    # m2_trace_proof.json intentionally omitted.

    app = create_app(_make_settings(artifacts_dir=str(tmp_path)))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/v1/evals/summary")

    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "available": True,
        "artifacts_dir": str(tmp_path),
        "ablation": ablation,
        "pgvector_plan": pgvector_plan,
        "ragas_sweep": None,
        "trace_proof": None,
    }


async def test_evals_summary_when_directory_missing(tmp_path: Path) -> None:
    missing_dir = tmp_path / "does-not-exist"
    app = create_app(_make_settings(artifacts_dir=str(missing_dir)))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/v1/evals/summary")

    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "available": False,
        "artifacts_dir": str(missing_dir),
        "ablation": None,
        "pgvector_plan": None,
        "ragas_sweep": None,
        "trace_proof": None,
    }


async def test_evals_summary_rejects_non_object_json(tmp_path: Path) -> None:
    (tmp_path / "ablation.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    app = create_app(_make_settings(artifacts_dir=str(tmp_path)))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/v1/evals/summary")

    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is False
    assert body["ablation"] is None


async def test_recent_traces_normalizes_waterfall_and_strips_pii_canaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_requests: list[tuple[str, str | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (
                request.url.path,
                request.url.params.get("service"),
                request.url.params.get("limit"),
            )
        )
        svc = request.url.params.get("service")
        if svc == "kestrel-api":
            return httpx.Response(
                200,
                json={"data": [_sample_jaeger_trace("t-api-1", "kestrel-api", 1_700_000_000_000)]},
            )
        if svc == "kestrel-mcp":
            return httpx.Response(
                200,
                json={
                    "data": [
                        _sample_jaeger_trace("t-mcp-1", "kestrel-mcp", 1_700_000_050_000),
                        # Duplicate trace ID with fewer spans should not replace richer record.
                        {
                            "traceID": "t-api-1",
                            "processes": {"p1": {"serviceName": "kestrel-mcp"}},
                            "spans": [
                                {
                                    "traceID": "t-api-1",
                                    "spanID": "only-one",
                                    "operationName": "stub",
                                    "references": [],
                                    "startTime": 1_700_000_000_000,
                                    "duration": 100,
                                    "tags": [],
                                    "processID": "p1",
                                }
                            ],
                        },
                    ]
                },
            )
        return httpx.Response(404, json={"error": "unexpected service"})

    _patch_jaeger_client(monkeypatch, handler)
    app = create_app(_make_settings(jaeger_query_url="http://jaeger.test:16686/"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/v1/traces/recent?limit=10")

    assert resp.status_code == 200
    assert seen_requests == [
        ("/api/traces", "kestrel-api", "10"),
        ("/api/traces", "kestrel-mcp", "10"),
    ]

    raw_text = resp.text
    for canary in (
        "CANARY_LEAK",
        "CANARY_KESTREL_STR",
        "CANARY_BODY",
        "CANARY_SQL",
        "CANARY_PROC",
        "CANARY_LOG",
        "secret.user_prompt",
        "db.statement",
    ):
        assert canary not in raw_text

    body = resp.json()
    assert body["jaeger_available"] is True
    assert body["jaeger_url"] == "http://jaeger.test:16686"
    assert body["error"] is None
    assert len(body["traces"]) == 2
    # Most recent trace comes first.
    assert [t["trace_id"] for t in body["traces"]] == ["t-mcp-1", "t-api-1"]

    api_trace = body["traces"][1]
    assert api_trace["service_name"] == "kestrel-api"
    assert api_trace["root_operation"] == "POST /v1/query"
    assert api_trace["start_time_unix_ms"] == 1_700_000_000.0
    assert api_trace["duration_ms"] == 10.0
    assert api_trace["span_count"] == 2

    spans = api_trace["spans"]
    assert [s["span_id"] for s in spans] == ["t-api-1-root", "t-api-1-child"]
    assert spans[0]["parent_span_id"] is None
    assert spans[0]["start_time_offset_ms"] == 0.0
    assert spans[0]["duration_ms"] == 10.0
    assert spans[0]["attributes"] == {
        "http.method": "POST",
        "http.route": "/v1/query",
        "http.status_code": 200,
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": "ask_grounded_agent",
        "mcp.method.name": "tools/call",
        "mcp.protocol.version": "2026-07-28",
        "fastmcp.server.name": "kestrel",
        "fastmcp.component.type": "tool",
        "kestrel.attempts": 2,
        "kestrel.grounded": True,
        "kestrel.mean_rrf": 0.0195,
        "kestrel.abstention_reason": "below_confidence_floor",
        "kestrel.transport": "http",
    }

    assert spans[1]["parent_span_id"] == "t-api-1-root"
    assert spans[1]["start_time_offset_ms"] == 2.5
    assert spans[1]["duration_ms"] == 4.0
    assert spans[1]["attributes"] == {
        "db.system": "postgresql",
        "db.operation.name": "SELECT",
        "kestrel.row_count": 5,
        "kestrel.has_filter": False,
    }


async def test_recent_traces_filters_single_service(monkeypatch: pytest.MonkeyPatch) -> None:
    queried_services: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        svc = request.url.params.get("service")
        queried_services.append(svc)
        return httpx.Response(
            200,
            json={"data": [_sample_jaeger_trace("t-mcp-only", "kestrel-mcp", 1_700_000_000_000)]},
        )

    _patch_jaeger_client(monkeypatch, handler)
    app = create_app(_make_settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/v1/traces/recent?service=kestrel-mcp&limit=5")

    assert resp.status_code == 200
    assert queried_services == ["kestrel-mcp"]
    body = resp.json()
    assert body["jaeger_available"] is True
    assert [t["trace_id"] for t in body["traces"]] == ["t-mcp-only"]


async def test_recent_traces_returns_offline_payload_when_jaeger_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_jaeger_client(monkeypatch, handler)
    app = create_app(_make_settings(jaeger_query_url="http://jaeger.offline:16686"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/v1/traces/recent")

    assert resp.status_code == 200
    assert resp.json() == {
        "jaeger_available": False,
        "jaeger_url": "http://jaeger.offline:16686",
        "traces": [],
        "error": "jaeger_unreachable",
    }


async def test_recent_traces_rejects_invalid_service_and_limit() -> None:
    app = create_app(_make_settings())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        bad_service = await client.get("/v1/traces/recent?service=unknown-service")
        bad_limit_low = await client.get("/v1/traces/recent?limit=0")
        bad_limit_high = await client.get("/v1/traces/recent?limit=51")

    assert bad_service.status_code == 422
    assert bad_limit_low.status_code == 422
    assert bad_limit_high.status_code == 422


def test_settings_supports_console_env_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JAEGER_QUERY_URL", "http://custom-jaeger:16686")
    monkeypatch.setenv("ARTIFACTS_DIR", "/tmp/custom-artifacts")
    settings = Settings()
    assert settings.jaeger_query_url == "http://custom-jaeger:16686"
    assert settings.artifacts_dir == "/tmp/custom-artifacts"
