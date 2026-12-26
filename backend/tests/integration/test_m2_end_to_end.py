"""End-to-end M2 integration tests against live seeded kestrel-postgres."""

from __future__ import annotations

import json
from typing import Any

import httpx
from fastmcp import Client

from kestrel.config import Settings
from kestrel.entrypoints.api_main import create_app
from kestrel.entrypoints.mcp_main import create_mcp_server

_GROUNDED_QUESTION = "How does pgvector halfvec reduce HNSW index memory?"
_UNANSWERABLE_QUESTION = "zxqvbnm plokijuhy nonexisting mars protocol 9999"


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: ") :]
            elif line.startswith("data: "):
                data_raw = line[len("data: ") :]
        assert event_name, f"Missing event name in SSE block: {block!r}"
        assert data_raw, f"Missing data payload in SSE block: {block!r}"
        parsed = json.loads(data_raw)
        assert isinstance(parsed, dict)
        events.append((event_name, parsed))
    return events


def _unwrap_tool_data(call_result: Any) -> dict[str, Any]:
    data = getattr(call_result, "data", None)
    if isinstance(data, dict):
        return data
    if call_result.content:
        parsed = json.loads(call_result.content[0].text)
        if isinstance(parsed, dict):
            return parsed
    raise AssertionError(f"Unexpected MCP tool result: {call_result!r}")


async def test_m2_fastapi_and_mcp_end_to_end() -> None:
    settings = Settings()
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)

    async with app.router.lifespan_context(app):
        pool = app.state.db_pool
        assert pool is not None

        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Grounded JSON query.
            grounded_resp = await client.post(
                "/v1/query",
                json={"question": _GROUNDED_QUESTION},
            )
            assert grounded_resp.status_code == 200
            grounded_body = grounded_resp.json()
            assert grounded_body["response"]["grounded"] is True
            assert len(grounded_body["response"]["citations"]) >= 1
            assert grounded_body["trace_id"] is not None

            first_doc_id = grounded_body["response"]["citations"][0]["document_id"]

            # 2. Grounded SSE streaming query.
            sse_resp = await client.post(
                "/v1/query",
                json={"question": _GROUNDED_QUESTION, "stream": True},
            )
            assert sse_resp.status_code == 200
            assert sse_resp.headers["content-type"].startswith("text/event-stream")
            sse_events = _parse_sse_events(sse_resp.text)
            event_names = [name for name, _ in sse_events]
            assert "step" in event_names
            assert "answer" in event_names
            assert "done" in event_names

            # 3. Unanswerable off-corpus query abstains cleanly.
            abstain_resp = await client.post(
                "/v1/query",
                json={"question": _UNANSWERABLE_QUESTION},
            )
            assert abstain_resp.status_code == 200
            abstain_body = abstain_resp.json()
            assert abstain_body["response"]["grounded"] is False
            assert abstain_body["response"]["abstention_reason"] is not None

            # 4. Inspect document chunks via HTTP.
            chunks_resp = await client.get(f"/v1/documents/{first_doc_id}/chunks")
            assert chunks_resp.status_code == 200
            chunks_body = chunks_resp.json()
            assert isinstance(chunks_body, list)
            assert len(chunks_body) >= 1
            assert chunks_body[0]["document_id"] == first_doc_id

        # 5. FastMCP tools against the same live PostgreSQL pool (cleanly closed by lifespan).
        async def _live_pool_provider() -> Any:
            return pool

        mcp_server = create_mcp_server(settings, pool_provider=_live_pool_provider)
        async with Client(mcp_server) as mcp_client:
            status_data = _unwrap_tool_data(await mcp_client.call_tool("kestrel_status", {}))
            assert status_data["milestone"] == "M2"
            assert status_data["status"] == "ok"

            search_data = _unwrap_tool_data(
                await mcp_client.call_tool(
                    "search_knowledge_base",
                    {"query": "pgvector halfvec", "top_k": 5},
                )
            )
            assert len(search_data["results"]) >= 1

            agent_grounded = _unwrap_tool_data(
                await mcp_client.call_tool(
                    "ask_grounded_agent",
                    {"question": _GROUNDED_QUESTION},
                )
            )
            assert agent_grounded["grounded"] is True
            assert len(agent_grounded["citations"]) >= 1
            assert agent_grounded["trace_id"] is not None

            agent_abstained = _unwrap_tool_data(
                await mcp_client.call_tool(
                    "ask_grounded_agent",
                    {"question": _UNANSWERABLE_QUESTION},
                )
            )
            assert agent_abstained["grounded"] is False
            assert agent_abstained["abstention_reason"] is not None

            cited_doc_id = agent_grounded["citations"][0]["document_id"]
            inspected = _unwrap_tool_data(
                await mcp_client.call_tool(
                    "inspect_document_chunks",
                    {"document_id": cited_doc_id},
                )
            )
            assert inspected["document_id"] == cited_doc_id
            assert inspected["chunk_count"] >= 1
            assert len(inspected["chunks"]) == inspected["chunk_count"]
