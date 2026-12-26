#!/usr/bin/env python3
"""Live end-to-end smoke, SSE, trace privacy, and DOM/landmark verifier for M4 console.

Note: Playwright browser binaries are not installed in this environment, so this script
verifies the running Next.js 15 production server (`next start`) and FastAPI backend
(`uvicorn`) directly over HTTP/SSE plus stdlib HTML landmark parsing.

By default it spawns temporary ``kestrel-api`` (:8000) and ``next start`` (:3000)
subprocesses (with ``OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false``) and
always terminates them cleanly in ``finally``. Pass ``--no-spawn`` to target already
running servers.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"

DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_UI_URL = "http://127.0.0.1:3000"
DEFAULT_JAEGER_URL = "http://localhost:16686"
DEFAULT_OTLP_ENDPOINT = "http://localhost:4317"

GROUNDED_QUERY = "How does pgvector halfvec reduce HNSW index memory?"
UNANSWERABLE_QUERY = "zxqvbnm plokijuhy nonexisting mars protocol 9999"
CANARY_TOKEN = "CANARY_M4_CONSOLE_9412"

NEXT_ERROR_MARKERS = (
    "__next_error__",
    "NEXT_HTTP_ERROR_FALLBACK",
    "NEXT_ERROR_CODE",
    "M0 Shell",
)

ROUTE_EXPECTATIONS: tuple[tuple[str, str], ...] = (
    ("/", "Playground"),
    ("/evals", "Evaluation"),
    ("/traces", "Trace"),
)


class LandmarkHTMLParser(HTMLParser):
    """Collect semantic HTML landmarks and accessibility attributes from SSR markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.has_header = False
        self.nav_aria_labels: list[str] = []
        self.main_ids: list[str] = []
        self.h1_count = 0
        self.skip_link_found = False
        self.nav_hrefs: set[str] = set()
        self.aria_current_hrefs: set[str] = set()
        self._in_nav = False
        self._in_title = False
        self.title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key.lower(): (val or "") for key, val in attrs}
        lower = tag.lower()
        if lower == "html":
            self.html_lang = attr_map.get("lang")
        elif lower == "header":
            self.has_header = True
        elif lower == "nav":
            self._in_nav = True
            self.nav_aria_labels.append(attr_map.get("aria-label", ""))
        elif lower == "main":
            self.main_ids.append(attr_map.get("id", ""))
        elif lower == "h1":
            self.h1_count += 1
        elif lower == "title":
            self._in_title = True
        elif lower == "a":
            href = attr_map.get("href", "")
            if href == "#main-content":
                self.skip_link_found = True
            if self._in_nav and href:
                self.nav_hrefs.add(href)
            if attr_map.get("aria-current") == "page" and href:
                self.aria_current_hrefs.add(href)

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "nav":
            self._in_nav = False
        elif lower == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)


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


def _wait_for_http(
    url: str,
    *,
    proc: subprocess.Popen[str] | None = None,
    timeout_s: float = 30.0,
) -> None:
    deadline = time.monotonic() + timeout_s
    last_error: str | None = None
    with httpx.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            if proc is not None and proc.poll() is not None:
                stdout, stderr = proc.communicate(timeout=2.0)
                raise RuntimeError(
                    f"Process exited early (code {proc.returncode}) waiting for {url}.\n"
                    f"STDOUT:\n{stdout[-2000:]}\nSTDERR:\n{stderr[-2000:]}"
                )
            try:
                resp = client.get(url)
                if resp.status_code < 500:
                    return
                last_error = f"HTTP {resp.status_code}"
            except Exception as exc:  # noqa: BLE001
                last_error = repr(exc)
            time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {url} after {timeout_s}s: {last_error}")


def _terminate_process(proc: subprocess.Popen[str] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=8.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5.0)


def _verify_evals_summary(client: httpx.Client, api_url: str) -> dict[str, Any]:
    resp = client.get(f"{api_url}/v1/evals/summary")
    assert resp.status_code == 200, f"/v1/evals/summary returned {resp.status_code}: {resp.text}"
    payload = resp.json()
    assert payload.get("available") is True, f"evals summary unavailable: {payload}"

    ablation = payload.get("ablation")
    assert isinstance(ablation, dict), "ablation artifact missing"
    assert isinstance(ablation.get("profiles"), dict) and len(ablation["profiles"]) == 5
    assert isinstance(ablation.get("adr_003_decision"), dict)
    assert ablation["adr_003_decision"]["enable_reranker_recommended"] is False

    pgvector_plan = payload.get("pgvector_plan")
    assert isinstance(pgvector_plan, dict), "pgvector_plan artifact missing"
    assert "seeded_corpus" in pgvector_plan

    ragas_sweep = payload.get("ragas_sweep")
    assert isinstance(ragas_sweep, dict), "ragas_sweep artifact missing"
    assert isinstance(ragas_sweep.get("overall"), dict)
    assert isinstance(ragas_sweep.get("by_category"), dict)

    trace_proof = payload.get("trace_proof")
    assert isinstance(trace_proof, dict), "trace_proof artifact missing"

    return {
        "available": True,
        "ablation_profiles": sorted(ablation["profiles"].keys()),
        "enable_reranker_recommended": ablation["adr_003_decision"]["enable_reranker_recommended"],
        "ragas_faithfulness": ragas_sweep["overall"].get("faithfulness"),
        "ragas_p95_ms": ragas_sweep["overall"].get("retrieval_p95_ms"),
    }


def _verify_query_and_chunks(client: httpx.Client, api_url: str) -> dict[str, Any]:
    # Grounded SSE query
    with client.stream(
        "POST",
        f"{api_url}/v1/query",
        json={"question": GROUNDED_QUERY, "stream": True},
        timeout=30.0,
    ) as resp:
        assert resp.status_code == 200, f"grounded /v1/query returned {resp.status_code}"
        content_type = resp.headers.get("content-type", "")
        assert "text/event-stream" in content_type, f"expected SSE, got {content_type}"
        body = resp.read().decode("utf-8")

    events = _parse_sse_events(body)
    names = [name for name, _ in events]
    assert "step" in names and "answer" in names and "done" in names, f"unexpected SSE: {names}"
    assert names.index("answer") < names.index("done"), f"answer must precede done: {names}"

    answer_payload = next(data for name, data in events if name == "answer")
    assert answer_payload.get("grounded") is True, f"expected grounded answer: {answer_payload}"
    citations = answer_payload.get("citations") or []
    assert len(citations) > 0, "grounded answer returned zero citations"
    first_doc_id = citations[0]["document_id"]
    grounded_trace_id = answer_payload.get("trace_id")
    assert isinstance(grounded_trace_id, str) and len(grounded_trace_id) == 32

    # Citation document chunk drawer endpoint
    chunk_resp = client.get(f"{api_url}/v1/documents/{first_doc_id}/chunks")
    assert chunk_resp.status_code == 200, f"chunks endpoint returned {chunk_resp.status_code}"
    chunks = chunk_resp.json()
    assert isinstance(chunks, list) and len(chunks) > 0, "document chunks list empty"
    for key in ("id", "document_id", "chunk_index", "content", "token_count", "metadata"):
        assert key in chunks[0], f"missing chunk field: {key}"

    # Unanswerable SSE query
    with client.stream(
        "POST",
        f"{api_url}/v1/query",
        json={"question": UNANSWERABLE_QUERY, "stream": True},
        timeout=30.0,
    ) as resp:
        assert resp.status_code == 200, f"unanswerable /v1/query returned {resp.status_code}"
        unans_events = _parse_sse_events(resp.read().decode("utf-8"))
    unans_answer = next(data for name, data in unans_events if name == "answer")
    assert unans_answer.get("grounded") is False, f"expected abstention: {unans_answer}"
    assert unans_answer.get("abstention_reason"), "missing abstention_reason"

    # Canary query for PII trace suppression verification
    canary_resp = client.post(
        f"{api_url}/v1/query",
        json={"question": f"{CANARY_TOKEN} {GROUNDED_QUERY}", "stream": False},
        timeout=30.0,
    )
    assert canary_resp.status_code == 200, f"canary /v1/query returned {canary_resp.status_code}"

    return {
        "grounded_sse_events": names,
        "grounded_citations": len(citations),
        "grounded_trace_id": grounded_trace_id,
        "chunks_fetched": len(chunks),
        "unanswerable_abstention_reason": unans_answer["abstention_reason"],
    }


def _verify_traces_recent(
    client: httpx.Client,
    api_url: str,
    *,
    target_trace_id: str,
) -> dict[str, Any]:
    # Invalid service must fail with 422
    bad_resp = client.get(f"{api_url}/v1/traces/recent", params={"service": "invalid-svc"})
    assert bad_resp.status_code == 422, (
        f"expected 422 for invalid service, got {bad_resp.status_code}"
    )

    deadline = time.monotonic() + 15.0
    payload: dict[str, Any] = {}
    found_target = False
    while time.monotonic() < deadline:
        resp = client.get(f"{api_url}/v1/traces/recent", params={"limit": 20})
        assert resp.status_code == 200, (
            f"/v1/traces/recent returned {resp.status_code}: {resp.text}"
        )
        payload = resp.json()
        assert payload.get("jaeger_available") is True, f"Jaeger unavailable: {payload}"
        traces = payload.get("traces") or []
        if any(t.get("trace_id") == target_trace_id for t in traces):
            found_target = True
            break
        if len(traces) > 0:
            # Keep polling briefly so the freshly emitted target trace arrives
            time.sleep(0.5)
        else:
            time.sleep(0.5)

    traces = payload.get("traces") or []
    assert len(traces) > 0, "Jaeger returned zero traces"

    # Confirm span ordering and zero canary leak across all returned traces
    raw_serialized = json.dumps(payload)
    assert CANARY_TOKEN not in raw_serialized, "PII canary leaked into /v1/traces/recent!"

    for trace in traces:
        spans = trace.get("spans") or []
        offsets = [span["start_time_offset_ms"] for span in spans]
        assert offsets == sorted(offsets), f"spans not sorted for trace {trace.get('trace_id')}"

    api_resp = client.get(
        f"{api_url}/v1/traces/recent",
        params={"service": "kestrel-api", "limit": 5},
    )
    assert api_resp.status_code == 200
    api_traces = api_resp.json().get("traces") or []
    assert len(api_traces) > 0, "expected kestrel-api traces"
    assert all(t.get("service_name") == "kestrel-api" for t in api_traces)

    return {
        "jaeger_available": True,
        "total_traces": len(traces),
        "kestrel_api_traces": len(api_traces),
        "found_live_grounded_trace": found_target,
        "canary_leak_detected": False,
    }


def _verify_frontend_routes(client: httpx.Client, ui_url: str) -> dict[str, Any]:
    route_results: dict[str, Any] = {}
    for route, expected_marker in ROUTE_EXPECTATIONS:
        resp = client.get(f"{ui_url}{route}", follow_redirects=True)
        assert resp.status_code == 200, f"UI {route} returned {resp.status_code}"
        html = resp.text
        for bad_marker in NEXT_ERROR_MARKERS:
            assert bad_marker not in html, f"UI {route} contains forbidden marker {bad_marker!r}"
        assert expected_marker.lower() in html.lower(), (
            f"UI {route} missing expected content marker {expected_marker!r}"
        )

        parser = LandmarkHTMLParser()
        parser.feed(html)
        assert parser.html_lang == "en", (
            f"UI {route} missing <html lang='en'>, got {parser.html_lang!r}"
        )
        assert parser.has_header, f"UI {route} missing <header> landmark"
        assert any(label.strip() for label in parser.nav_aria_labels), (
            f"UI {route} missing <nav aria-label=...>"
        )
        assert "main-content" in parser.main_ids, f"UI {route} missing <main id='main-content'>"
        assert parser.skip_link_found, f"UI {route} missing skip-to-main link (#main-content)"
        assert parser.h1_count >= 1, f"UI {route} missing <h1> heading"
        assert {"/", "/evals", "/traces"}.issubset(parser.nav_hrefs), (
            f"UI {route} missing nav links: {parser.nav_hrefs}"
        )
        assert route in parser.aria_current_hrefs, (
            f"UI {route} missing aria-current='page' on active link: {parser.aria_current_hrefs}"
        )

        route_results[route] = {
            "status_code": resp.status_code,
            "bytes": len(html),
            "h1_count": parser.h1_count,
            "aria_current": sorted(parser.aria_current_hrefs),
            "title": "".join(parser.title_parts).strip(),
        }
    return route_results


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify live M4 console API + Next.js SSR routes.")
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--ui-url", default=DEFAULT_UI_URL)
    parser.add_argument("--no-spawn", action="store_true", help="Target already running servers.")
    args = parser.parse_args()

    api_proc: subprocess.Popen[str] | None = None
    ui_proc: subprocess.Popen[str] | None = None

    try:
        if not args.no_spawn:
            api_env = os.environ.copy()
            api_env.update(
                {
                    "OTEL_EXPORTER_OTLP_ENDPOINT": DEFAULT_OTLP_ENDPOINT,
                    "JAEGER_QUERY_URL": DEFAULT_JAEGER_URL,
                    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "false",
                    "ENABLE_RERANKER": "false",
                }
            )
            api_proc = subprocess.Popen(
                [
                    "uv",
                    "run",
                    "uvicorn",
                    "kestrel.entrypoints.api_main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                cwd=BACKEND_DIR,
                env=api_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            _wait_for_http(f"{args.api_url}/readyz", proc=api_proc, timeout_s=30.0)

            ui_env = os.environ.copy()
            ui_env.update({"NEXT_PUBLIC_API_URL": args.api_url, "PORT": "3000"})
            ui_proc = subprocess.Popen(
                ["npx", "next", "start", "-H", "127.0.0.1", "-p", "3000"],
                cwd=FRONTEND_DIR,
                env=ui_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            _wait_for_http(f"{args.ui_url}/", proc=ui_proc, timeout_s=30.0)

        with httpx.Client(timeout=15.0) as client:
            evals_summary = _verify_evals_summary(client, args.api_url)
            query_summary = _verify_query_and_chunks(client, args.api_url)
            trace_summary = _verify_traces_recent(
                client,
                args.api_url,
                target_trace_id=query_summary["grounded_trace_id"],
            )
            ui_summary = _verify_frontend_routes(client, args.ui_url)

        report = {
            "status": "ok",
            "verification_mode": "http_sse_dom_landmark_smoke",
            "playwright_note": (
                "Playwright browser binaries are not installed in this environment; "
                "headless browser click/screenshot verification was not run."
            ),
            "evals": evals_summary,
            "query": query_summary,
            "traces": trace_summary,
            "frontend_routes": ui_summary,
        }
        print(json.dumps(report, indent=2))
        return 0
    finally:
        _terminate_process(ui_proc)
        _terminate_process(api_proc)


if __name__ == "__main__":
    sys.exit(main())
