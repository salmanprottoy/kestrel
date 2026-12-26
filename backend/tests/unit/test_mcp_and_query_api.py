"""Unit tests for POST /v1/query (JSON + SSE), document chunks API, and FastMCP tools."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from kestrel import __version__
from kestrel.config import Settings
from kestrel.domain.models import Chunk, RetrievedCandidate
from kestrel.entrypoints import api_main, mcp_main
from kestrel.entrypoints.mcp_main import create_mcp_server


def _test_settings() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://invalid:invalid@127.0.0.1:1/nonexistent",
        otel_exporter_otlp_endpoint="",
        otel_capture_message_content=False,
        llm_provider="deterministic",
        enable_reranker=False,
    )


def _make_candidates(doc_id: UUID, *, count: int = 3) -> list[RetrievedCandidate]:
    return [
        RetrievedCandidate(
            chunk_id=idx + 1,
            document_id=doc_id,
            content=f"pgvector halfvec chunk {idx + 1} halves HNSW memory usage.",
            metadata={"source_uri": f"docs/pgvector-{idx + 1}.md", "doc_type": "markdown"},
            rrf_score=0.02 - (idx * 0.002),
            semantic_score=0.9 - (idx * 0.05),
            lexical_score=0.8 - (idx * 0.05),
        )
        for idx in range(count)
    ]


def _make_chunks(doc_id: UUID, *, count: int = 2) -> list[Chunk]:
    return [
        Chunk(
            id=idx + 1,
            document_id=doc_id,
            chunk_index=idx,
            content=f"Chunk body {idx + 1} for document {doc_id}.",
            token_count=8,
            metadata={"doc_type": "markdown"},
        )
        for idx in range(count)
    ]


class _FakeVectorStore:
    """In-memory double replacing PostgresHybridAdapter in unit tests."""

    def __init__(
        self,
        *,
        candidates: list[RetrievedCandidate] | None = None,
        chunks: list[Chunk] | None = None,
        search_error: Exception | None = None,
        chunks_error: Exception | None = None,
        recorded_filters: list[dict[str, Any] | None] | None = None,
    ) -> None:
        self._candidates = list(candidates or [])
        self._chunks = list(chunks or [])
        self._search_error = search_error
        self._chunks_error = chunks_error
        self._recorded_filters = recorded_filters

    async def hybrid_search(
        self,
        query: str,
        embedding: Sequence[float],
        *,
        top_k: int = 20,
        candidate_k: int = 40,
        alpha: float = 0.5,
        ef_search: int = 100,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[RetrievedCandidate]:
        del query, embedding, candidate_k, alpha, ef_search
        if self._recorded_filters is not None:
            self._recorded_filters.append(metadata_filter)
        if self._search_error is not None:
            raise self._search_error
        return self._candidates[:top_k]

    async def get_document_chunks(self, document_id: UUID) -> list[Chunk]:
        if self._chunks_error is not None:
            raise self._chunks_error
        return [chunk for chunk in self._chunks if chunk.document_id == document_id]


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


async def test_query_endpoint_json_grounded_and_abstained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = uuid4()
    app = api_main.create_app(_test_settings())
    app.state.db_pool = object()

    store = _FakeVectorStore(candidates=_make_candidates(doc_id, count=3))
    monkeypatch.setattr(api_main, "PostgresHybridAdapter", lambda pool, embedding_dim=1536: store)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/v1/query",
            json={"question": "How does pgvector halfvec reduce memory?"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["response"]["grounded"] is True
        assert len(body["response"]["citations"]) >= 1
        assert body["candidates_considered"] == 3
        assert body["duration_ms"] >= 0.0
        assert "trace_id" in body

        # Empty retrieval triggers structured abstention.
        empty_store = _FakeVectorStore(candidates=[])
        monkeypatch.setattr(
            api_main,
            "PostgresHybridAdapter",
            lambda pool, embedding_dim=1536: empty_store,
        )
        abstain_resp = await client.post(
            "/v1/query",
            json={"question": "Unanswerable topic xyz"},
        )
        assert abstain_resp.status_code == 200
        abstain_body = abstain_resp.json()
        assert abstain_body["response"]["grounded"] is False
        assert abstain_body["response"]["abstention_reason"] == "no_candidates"
        assert abstain_body["response"]["citations"] == []


async def test_query_endpoint_validation_and_db_unavailable() -> None:
    app = api_main.create_app(_test_settings())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        blank_resp = await client.post("/v1/query", json={"question": "   \t  "})
        assert blank_resp.status_code == 422

        empty_resp = await client.post("/v1/query", json={"question": ""})
        assert empty_resp.status_code == 422

        unavailable_resp = await client.post("/v1/query", json={"question": "valid question"})
        assert unavailable_resp.status_code == 503
        assert unavailable_resp.json()["detail"]["reason"] == "database_unreachable"


async def test_query_endpoint_sse_stream_order_and_db_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = uuid4()
    app = api_main.create_app(_test_settings())
    app.state.db_pool = object()

    store = _FakeVectorStore(candidates=_make_candidates(doc_id, count=3))
    monkeypatch.setattr(api_main, "PostgresHybridAdapter", lambda pool, embedding_dim=1536: store)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/v1/query",
            json={"question": "Explain halfvec HNSW", "stream": True},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers["cache-control"] == "no-cache"

        events = _parse_sse_events(resp.text)
        names = [name for name, _ in events]
        assert "step" in names
        assert "answer" in names
        assert "done" in names
        assert names.index("step") < names.index("answer") < names.index("done")
        assert names[-1] == "done"

        answer_payload = dict(events)["answer"]
        assert answer_payload["grounded"] is True
        assert len(answer_payload["citations"]) >= 1

        done_payload = dict(events)["done"]
        assert done_payload["grounded"] is True
        assert "trace_id" in done_payload
        assert done_payload["candidates_considered"] == 3

        # Database failure during streaming emits a generic error SSE event.
        failing_store = _FakeVectorStore(search_error=asyncpg.PostgresError("boom"))
        monkeypatch.setattr(
            api_main,
            "PostgresHybridAdapter",
            lambda pool, embedding_dim=1536: failing_store,
        )
        err_resp = await client.post(
            "/v1/query",
            json={"question": "SENSITIVE_CANARY_999", "stream": True},
        )
        assert err_resp.status_code == 200
        err_events = _parse_sse_events(err_resp.text)
        assert err_events[-1] == ("error", {"reason": "database_error"})
        assert "SENSITIVE_CANARY_999" not in err_resp.text


async def test_get_document_chunks_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    doc_id = uuid4()
    other_id = uuid4()
    app = api_main.create_app(_test_settings())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        invalid_resp = await client.get("/v1/documents/not-a-uuid/chunks")
        assert invalid_resp.status_code == 422

        down_resp = await client.get(f"/v1/documents/{doc_id}/chunks")
        assert down_resp.status_code == 503

        app.state.db_pool = object()
        store = _FakeVectorStore(chunks=_make_chunks(doc_id, count=2))
        monkeypatch.setattr(
            api_main,
            "PostgresHybridAdapter",
            lambda pool, embedding_dim=1536: store,
        )

        ok_resp = await client.get(f"/v1/documents/{doc_id}/chunks")
        assert ok_resp.status_code == 200
        chunks = ok_resp.json()
        assert len(chunks) == 2
        assert chunks[0]["document_id"] == str(doc_id)
        assert chunks[0]["chunk_index"] == 0
        assert chunks[1]["chunk_index"] == 1

        empty_resp = await client.get(f"/v1/documents/{other_id}/chunks")
        assert empty_resp.status_code == 200
        assert empty_resp.json() == []


def _unwrap_tool_data(call_result: Any) -> dict[str, Any]:
    data = getattr(call_result, "data", None)
    if isinstance(data, dict):
        return data
    if call_result.content:
        parsed = json.loads(call_result.content[0].text)
        if isinstance(parsed, dict):
            return parsed
    raise AssertionError(f"Unexpected MCP tool result: {call_result!r}")


async def test_mcp_server_tools_and_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    doc_id = uuid4()
    recorded_filters: list[dict[str, Any] | None] = []
    store = _FakeVectorStore(
        candidates=_make_candidates(doc_id, count=3),
        chunks=_make_chunks(doc_id, count=2),
        recorded_filters=recorded_filters,
    )
    monkeypatch.setattr(mcp_main, "PostgresHybridAdapter", lambda pool, embedding_dim=1536: store)

    async def fake_pool_provider() -> object:
        return object()

    server = create_mcp_server(_test_settings(), pool_provider=fake_pool_provider)

    async with Client(server) as client:
        tools = await client.list_tools()
        tool_names = {tool.name for tool in tools}
        assert tool_names == {
            "kestrel_status",
            "search_knowledge_base",
            "inspect_document_chunks",
            "ask_grounded_agent",
        }

        status_data = _unwrap_tool_data(await client.call_tool("kestrel_status", {}))
        assert status_data == {
            "service": "kestrel",
            "version": __version__,
            "status": "ok",
            "milestone": "M2",
        }

        search_data = _unwrap_tool_data(
            await client.call_tool(
                "search_knowledge_base",
                {"query": "pgvector halfvec", "top_k": 2, "doc_type": "markdown"},
            )
        )
        assert len(search_data["results"]) == 2
        assert recorded_filters[-1] == {"doc_type": "markdown"}
        assert "trace_id" in search_data

        chunks_data = _unwrap_tool_data(
            await client.call_tool("inspect_document_chunks", {"document_id": str(doc_id)})
        )
        assert chunks_data["document_id"] == str(doc_id)
        assert chunks_data["chunk_count"] == 2
        assert len(chunks_data["chunks"]) == 2

        with pytest.raises(ToolError, match="Invalid document_id UUID"):
            await client.call_tool("inspect_document_chunks", {"document_id": "invalid-uuid"})

        agent_data = _unwrap_tool_data(
            await client.call_tool(
                "ask_grounded_agent",
                {"question": "How does pgvector halfvec reduce HNSW memory?"},
            )
        )
        assert agent_data["grounded"] is True
        assert len(agent_data["citations"]) >= 1
        assert agent_data["candidates_considered"] == 3
        assert agent_data["duration_ms"] >= 0.0
        assert isinstance(agent_data["steps"], list)
        assert len(agent_data["steps"]) >= 2
        assert "trace_id" in agent_data

    # Abstention path when no candidates are returned.
    empty_store = _FakeVectorStore(candidates=[])
    monkeypatch.setattr(
        mcp_main,
        "PostgresHybridAdapter",
        lambda pool, embedding_dim=1536: empty_store,
    )
    abstain_server = create_mcp_server(_test_settings(), pool_provider=fake_pool_provider)
    async with Client(abstain_server) as client:
        abstain_data = _unwrap_tool_data(
            await client.call_tool(
                "ask_grounded_agent",
                {"question": "Completely off-corpus question"},
            )
        )
        assert abstain_data["grounded"] is False
        assert abstain_data["abstention_reason"] == "no_candidates"
        assert abstain_data["citations"] == []
        assert len(abstain_data["steps"]) >= 2
