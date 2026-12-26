#!/usr/bin/env python3
"""Verify live FastMCP and FastAPI distributed traces in Jaeger with a PII leak audit.

Starts temporary ``kestrel-api`` (:8000) and ``kestrel-mcp`` (:8001) subprocesses
configured with ``OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false`` and
``FASTMCP_TELEMETRY_MODE=native``, exercises real Streamable HTTP MCP tools and
FastAPI HTTP/SSE endpoints with canary tokens, polls Jaeger for unified traces,
audits every span tag/log/process tag for canary or chunk-excerpt leakage, and
writes non-PII proof to ``artifacts/benchmarks/m2_trace_proof.json``.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastmcp import Client

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
OUTPUT_PATH = REPO_ROOT / "artifacts" / "benchmarks" / "m2_trace_proof.json"

API_BASE_URL = "http://127.0.0.1:8000"
MCP_URL = "http://127.0.0.1:8001/mcp"
JAEGER_BASE_URL = "http://localhost:16686"
OTLP_ENDPOINT = "http://localhost:4317"

CANARY_MCP_SEARCH = "CANARY_MCP_SEARCH_6104"
CANARY_MCP_AGENT = "CANARY_PII_7291"
CANARY_API_AGENT = "CANARY_API_8342"
UNANSWERABLE_QUERY = "zxqvbnm plokijuhy nonexisting mars protocol 9999"

REQUIRED_MCP_CHILD_SPANS = frozenset(
    {
        "kestrel.agent.run",
        "kestrel.agent.retrieve",
        "kestrel.hybrid_search",
        "kestrel.postgres.hybrid_search",
    }
)
REQUIRED_API_SPANS = frozenset(
    {
        "kestrel.agent.run",
        "kestrel.hybrid_search",
        "kestrel.postgres.hybrid_search",
    }
)


def _extract_mcp_payload(call_result: Any) -> dict[str, Any]:
    """Extract a JSON dict from a FastMCP CallToolResult."""
    structured = getattr(call_result, "structured_content", None)
    if isinstance(structured, dict):
        if (
            "result" in structured
            and len(structured) == 1
            and isinstance(structured["result"], dict)
        ):
            return structured["result"]
        return structured
    data = getattr(call_result, "data", None)
    if isinstance(data, dict):
        return data
    content = getattr(call_result, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
    raise AssertionError(f"Unable to parse MCP tool payload: {call_result!r}")


def _tags_to_dict(tags: list[dict[str, Any]]) -> dict[str, Any]:
    return {str(tag.get("key", "")): tag.get("value") for tag in tags}


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name: str | None = None
    data_lines: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip("\r")
        if not line:
            if event_name is not None and data_lines:
                events.append((event_name, json.loads("\n".join(data_lines))))
            event_name = None
            data_lines = []
            continue
        if line.startswith("event:"):
            event_name = line.partition(":")[2].strip()
        elif line.startswith("data:"):
            data_lines.append(line.partition(":")[2].strip())
    if event_name is not None and data_lines:
        events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def _wait_for_http(url: str, *, proc: subprocess.Popen[str], timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_error: str | None = None
    with httpx.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=2.0)
                raise RuntimeError(
                    f"Process exited early with code {proc.returncode} waiting for {url}.\n"
                    f"STDOUT:\n{stdout[-2000:]}\nSTDERR:\n{stderr[-2000:]}"
                )
            try:
                resp = client.get(url)
                if resp.status_code < 500:
                    return
                last_error = f"HTTP {resp.status_code}"
            except Exception as exc:
                last_error = str(exc)
            time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for {url} (last error: {last_error})")


def _wait_for_mcp_port(
    port_url: str, *, proc: subprocess.Popen[str], timeout_s: float = 20.0
) -> None:
    """Wait until the FastMCP Streamable HTTP server accepts HTTP connections."""
    deadline = time.monotonic() + timeout_s
    last_error: str | None = None
    with httpx.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=2.0)
                raise RuntimeError(
                    f"MCP process exited early with code {proc.returncode}.\n"
                    f"STDOUT:\n{stdout[-2000:]}\nSTDERR:\n{stderr[-2000:]}"
                )
            try:
                # Streamable HTTP responds (e.g. 400/405/406) once uvicorn is listening.
                resp = client.get(port_url)
                if resp.status_code < 500:
                    return
                last_error = f"HTTP {resp.status_code}"
            except Exception as exc:
                last_error = str(exc)
            time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for MCP server {port_url} (last error: {last_error})")


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5.0)


def _fetch_jaeger_traces(
    client: httpx.Client, service: str, limit: int = 25
) -> list[dict[str, Any]]:
    resp = client.get(
        f"{JAEGER_BASE_URL}/api/traces",
        params={"service": service, "limit": limit},
    )
    resp.raise_for_status()
    payload = resp.json()
    traces = payload.get("data", [])
    return traces if isinstance(traces, list) else []


def _find_mcp_trace(
    traces: list[dict[str, Any]],
    *,
    preferred_trace_id: str,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for tr in traces:
        if tr.get("traceID") != preferred_trace_id:
            continue
        spans = tr.get("spans", [])
        op_names = {str(s.get("operationName", "")) for s in spans}
        tool_span: dict[str, Any] | None = None
        for span in spans:
            tags = _tags_to_dict(span.get("tags", []))
            if (
                tags.get("gen_ai.operation.name") == "execute_tool"
                and tags.get("gen_ai.tool.name") == "ask_grounded_agent"
            ):
                tool_span = span
                break
        if tool_span is not None and REQUIRED_MCP_CHILD_SPANS.issubset(op_names):
            return tr, tool_span
    return None


def _is_query_http_span(span: dict[str, Any]) -> bool:
    op = str(span.get("operationName", ""))
    tags = _tags_to_dict(span.get("tags", []))
    http_target = str(
        tags.get("url.path") or tags.get("http.target") or tags.get("http.route") or ""
    )
    return "/v1/query" in op or "/v1/query" in http_target


def _find_api_trace(
    traces: list[dict[str, Any]],
    *,
    preferred_trace_id: str,
) -> dict[str, Any] | None:
    for tr in traces:
        if tr.get("traceID") != preferred_trace_id:
            continue
        spans = tr.get("spans", [])
        op_names = {str(s.get("operationName", "")) for s in spans}
        has_query_http = any(_is_query_http_span(s) for s in spans)
        if has_query_http and REQUIRED_API_SPANS.issubset(op_names):
            return tr
    return None


def _audit_traces_for_leaks(
    traces: list[dict[str, Any]],
    *,
    canary_strings: list[str],
    excerpt_prefixes: list[str],
) -> list[dict[str, str]]:
    """Scan every span tag, log field, and process tag for forbidden substrings."""
    needles: list[tuple[str, str]] = [(f"canary:{c}", c) for c in canary_strings if c]
    for idx, prefix in enumerate(excerpt_prefixes):
        if len(prefix) >= 12:
            needles.append((f"excerpt_prefix_{idx}", prefix))

    leaks: list[dict[str, str]] = []
    for tr in traces:
        trace_id = str(tr.get("traceID", ""))
        processes = tr.get("processes", {}) or {}
        for proc_id, proc in processes.items():
            for tag in proc.get("tags", []) or []:
                key = str(tag.get("key", ""))
                val = str(tag.get("value", ""))
                for label, needle in needles:
                    if needle in val or needle in key:
                        leaks.append(
                            {
                                "trace_id": trace_id,
                                "location": f"process:{proc_id}:{key}",
                                "label": label,
                            }
                        )
        for span in tr.get("spans", []) or []:
            op = str(span.get("operationName", ""))
            for tag in span.get("tags", []) or []:
                key = str(tag.get("key", ""))
                val = str(tag.get("value", ""))
                for label, needle in needles:
                    if needle in val or needle in key:
                        leaks.append(
                            {
                                "trace_id": trace_id,
                                "location": f"span:{op}:tag:{key}",
                                "label": label,
                            }
                        )
            for log_entry in span.get("logs", []) or []:
                for field in log_entry.get("fields", []) or []:
                    key = str(field.get("key", ""))
                    val = str(field.get("value", ""))
                    for label, needle in needles:
                        if needle in val or needle in key:
                            leaks.append(
                                {
                                    "trace_id": trace_id,
                                    "location": f"span:{op}:log:{key}",
                                    "label": label,
                                }
                            )
    return leaks


def _summarize_trace_for_debug(traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for tr in traces[:5]:
        spans_summary = []
        for s in tr.get("spans", []):
            tags = _tags_to_dict(s.get("tags", []))
            spans_summary.append(
                {
                    "operationName": s.get("operationName"),
                    "spanID": s.get("spanID"),
                    "references": s.get("references"),
                    "gen_ai_tags": {k: v for k, v in tags.items() if k.startswith("gen_ai.")},
                    "http_tags": {k: v for k, v in tags.items() if k.startswith(("http.", "url."))},
                }
            )
        summary.append({"traceID": tr.get("traceID"), "spans": spans_summary})
    return summary


def _extract_genai_attrs(tool_span: dict[str, Any]) -> dict[str, Any]:
    tags = _tags_to_dict(tool_span.get("tags", []))
    return {
        k: v
        for k, v in sorted(tags.items())
        if k.startswith("gen_ai.") or k.startswith("mcp.") or k.startswith("fastmcp.")
    }


async def _exercise_mcp() -> dict[str, Any]:
    async with Client(MCP_URL) as client:
        status_payload = _extract_mcp_payload(await client.call_tool("kestrel_status", {}))
        assert status_payload.get("milestone") == "M2", f"Unexpected status: {status_payload}"

        search_payload = _extract_mcp_payload(
            await client.call_tool(
                "search_knowledge_base",
                {"query": f"pgvector halfvec {CANARY_MCP_SEARCH}", "top_k": 5},
            )
        )
        assert "results" in search_payload, f"Unexpected search payload: {search_payload}"

        agent_payload = _extract_mcp_payload(
            await client.call_tool(
                "ask_grounded_agent",
                {
                    "question": (
                        f"How does pgvector halfvec reduce HNSW index memory? {CANARY_MCP_AGENT}"
                    )
                },
            )
        )
        assert agent_payload.get("grounded") is True, f"MCP agent did not ground: {agent_payload}"
        citations = agent_payload.get("citations") or []
        assert len(citations) >= 1, f"MCP agent returned no citations: {agent_payload}"
        trace_id = agent_payload.get("trace_id")
        assert isinstance(trace_id, str) and len(trace_id) == 32, (
            f"Missing MCP trace_id: {agent_payload}"
        )

        first_doc_id = str(citations[0]["document_id"])
        chunks_payload = _extract_mcp_payload(
            await client.call_tool("inspect_document_chunks", {"document_id": first_doc_id})
        )
        assert chunks_payload.get("chunk_count", 0) >= 1, f"No chunks returned: {chunks_payload}"

        excerpt_prefixes = [
            str(c.get("excerpt", ""))[:40]
            for c in citations
            if isinstance(c.get("excerpt"), str) and len(c.get("excerpt", "")) >= 12
        ]
        return {
            "status_milestone": status_payload.get("milestone"),
            "search_candidate_count": len(search_payload.get("results") or []),
            "agent_grounded": True,
            "agent_citation_count": len(citations),
            "agent_attempts": agent_payload.get("attempts"),
            "agent_trace_id_returned": trace_id,
            "inspect_chunk_count": chunks_payload.get("chunk_count"),
            "excerpt_prefixes": excerpt_prefixes,
        }


def _exercise_api() -> dict[str, Any]:
    with httpx.Client(base_url=API_BASE_URL, timeout=20.0) as client:
        # 1. Grounded JSON query with canary
        r_json = client.post(
            "/v1/query",
            json={
                "question": (
                    f"How does pgvector halfvec reduce HNSW index memory? {CANARY_API_AGENT}"
                ),
                "stream": False,
            },
        )
        assert r_json.status_code == 200, (
            f"API JSON query failed: {r_json.status_code} {r_json.text}"
        )
        body = r_json.json()
        resp = body.get("response") or {}
        assert resp.get("grounded") is True, f"API query did not ground: {body}"
        citations = resp.get("citations") or []
        assert len(citations) >= 1, f"API query returned no citations: {body}"
        trace_id = body.get("trace_id")
        assert isinstance(trace_id, str) and len(trace_id) == 32, f"Missing API trace_id: {body}"

        # 2. SSE streaming query
        r_sse = client.post(
            "/v1/query",
            json={
                "question": "How does pgvector halfvec reduce HNSW index memory?",
                "stream": True,
            },
        )
        assert r_sse.status_code == 200, f"API SSE query failed: {r_sse.status_code}"
        assert "text/event-stream" in r_sse.headers.get("content-type", ""), (
            f"Unexpected SSE content-type: {r_sse.headers.get('content-type')}"
        )
        sse_events = _parse_sse_events(r_sse.text)
        sse_event_names = [name for name, _ in sse_events]
        for required in ("step", "answer", "done"):
            assert required in sse_event_names, (
                f"Missing SSE event '{required}' in {sse_event_names}"
            )

        # 3. Unanswerable abstention query
        r_abstain = client.post(
            "/v1/query",
            json={"question": UNANSWERABLE_QUERY, "stream": False},
        )
        assert r_abstain.status_code == 200, f"Abstention query failed: {r_abstain.status_code}"
        abstain_resp = (r_abstain.json() or {}).get("response") or {}
        assert abstain_resp.get("grounded") is False, f"Expected abstention: {abstain_resp}"
        assert abstain_resp.get("abstention_reason") is not None, (
            f"Expected abstention_reason: {abstain_resp}"
        )

        excerpt_prefixes = [
            str(c.get("excerpt", ""))[:40]
            for c in citations
            if isinstance(c.get("excerpt"), str) and len(c.get("excerpt", "")) >= 12
        ]
        return {
            "json_grounded": True,
            "json_citation_count": len(citations),
            "json_attempts": resp.get("attempts"),
            "json_trace_id_returned": trace_id,
            "sse_verified": True,
            "sse_event_types": sorted(set(sse_event_names)),
            "abstention_verified": True,
            "abstention_reason": abstain_resp.get("abstention_reason"),
            "excerpt_prefixes": excerpt_prefixes,
        }


def _build_env(service_name: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "OTEL_SERVICE_NAME": service_name,
            "OTEL_EXPORTER_OTLP_ENDPOINT": OTLP_ENDPOINT,
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false",
            "FASTMCP_TELEMETRY_MODE": "native",
            "DATABASE_URL": env.get(
                "DATABASE_URL", "postgresql+asyncpg://kestrel:kestrel@localhost:5432/kestrel"
            ),
        }
    )
    if extra:
        env.update(extra)
    return env


def main() -> int:
    start_time_iso = datetime.now(UTC).isoformat()
    api_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "kestrel.entrypoints.api_main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        cwd=str(BACKEND_DIR),
        env=_build_env("kestrel-api"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    mcp_proc = subprocess.Popen(
        [sys.executable, "-m", "kestrel.entrypoints.mcp_main"],
        cwd=str(BACKEND_DIR),
        env=_build_env("kestrel-mcp", {"MCP_HOST": "127.0.0.1", "MCP_PORT": "8001"}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        _wait_for_http(f"{API_BASE_URL}/readyz", proc=api_proc, timeout_s=20.0)
        _wait_for_mcp_port(MCP_URL, proc=mcp_proc, timeout_s=20.0)

        mcp_checks = asyncio.run(_exercise_mcp())
        api_checks = _exercise_api()

        excerpt_prefixes = sorted(
            set(mcp_checks.pop("excerpt_prefixes") + api_checks.pop("excerpt_prefixes"))
        )
        canaries = [CANARY_MCP_SEARCH, CANARY_MCP_AGENT, CANARY_API_AGENT]

        # Poll Jaeger up to 15s for OTel BatchSpanProcessor flush.
        mcp_match: tuple[dict[str, Any], dict[str, Any]] | None = None
        api_match: dict[str, Any] | None = None
        mcp_traces: list[dict[str, Any]] = []
        api_traces: list[dict[str, Any]] = []

        deadline = time.monotonic() + 15.0
        with httpx.Client(timeout=5.0) as jaeger:
            while time.monotonic() < deadline:
                mcp_traces = _fetch_jaeger_traces(jaeger, "kestrel-mcp", limit=25)
                api_traces = _fetch_jaeger_traces(jaeger, "kestrel-api", limit=25)
                mcp_match = _find_mcp_trace(
                    mcp_traces,
                    preferred_trace_id=mcp_checks["agent_trace_id_returned"],
                )
                api_match = _find_api_trace(
                    api_traces,
                    preferred_trace_id=api_checks["json_trace_id_returned"],
                )
                if mcp_match is not None and api_match is not None:
                    break
                time.sleep(0.5)

        if mcp_match is None:
            debug = json.dumps(_summarize_trace_for_debug(mcp_traces), indent=2)
            raise AssertionError(
                "No unified kestrel-mcp trace found in Jaeger.\n"
                f"Observed kestrel-mcp traces: {debug}"
            )
        if api_match is None:
            debug = json.dumps(_summarize_trace_for_debug(api_traces), indent=2)
            raise AssertionError(
                "No unified kestrel-api trace found in Jaeger.\n"
                f"Observed kestrel-api traces: {debug}"
            )

        mcp_trace, mcp_tool_span = mcp_match
        mcp_span_names = sorted(
            {str(s.get("operationName", "")) for s in mcp_trace.get("spans", [])}
        )
        api_span_names = sorted(
            {str(s.get("operationName", "")) for s in api_match.get("spans", [])}
        )
        genai_attrs = _extract_genai_attrs(mcp_tool_span)

        # Audit ALL inspected Jaeger traces for canary and excerpt leaks.
        all_inspected = mcp_traces + api_traces
        leaks = _audit_traces_for_leaks(
            all_inspected,
            canary_strings=canaries,
            excerpt_prefixes=excerpt_prefixes,
        )
        assert not leaks, f"PII leak detected in Jaeger traces: {json.dumps(leaks, indent=2)}"

        proof = {
            "verified_at_utc": start_time_iso,
            "jaeger_base_url": JAEGER_BASE_URL,
            "otlp_endpoint": OTLP_ENDPOINT,
            "otel_capture_message_content": False,
            "fastmcp_telemetry_mode": "native",
            "mcp_verification": {
                **mcp_checks,
                "jaeger_trace_id": mcp_trace.get("traceID"),
                "span_names": mcp_span_names,
                "genai_attributes": genai_attrs,
            },
            "api_verification": {
                **api_checks,
                "jaeger_trace_id": api_match.get("traceID"),
                "span_names": api_span_names,
            },
            "pii_audit": {
                "traces_inspected": len(all_inspected),
                "canary_checks": [
                    "CANARY_MCP_SEARCH_6104",
                    "CANARY_PII_7291",
                    "CANARY_API_8342",
                ],
                "excerpt_prefix_checks_count": len(excerpt_prefixes),
                "pii_leak_count": len(leaks),
            },
        }

        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")

        print(json.dumps(proof, indent=2))
        return 0
    finally:
        _terminate_process(mcp_proc)
        _terminate_process(api_proc)


if __name__ == "__main__":
    raise SystemExit(main())
