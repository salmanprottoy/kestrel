"""Integration tests for POST /v1/ingest and POST /v1/search against PostgreSQL."""

from __future__ import annotations

from uuid import uuid4

import asyncpg
import httpx

from kestrel.config import Settings
from kestrel.entrypoints.api_main import create_app


async def test_api_ingest_search_and_validation() -> None:
    run_id = uuid4().hex
    uri = f"test://m1-api/{run_id}/guide.md"
    unique_token = f"kestrelapi{run_id[:8]}"
    settings = Settings()
    app = create_app(settings)

    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        pool: asyncpg.Pool = app.state.db_pool
        try:
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                content_v1 = (
                    f"# API Integration Guide {unique_token}\n\n"
                    f"## Retrieval\n\nHybrid search indexes {unique_token} with halfvec.\n\n"
                    f"## Telemetry\n\nExports aggregate spans without raw queries.\n"
                )

                # First ingest succeeds with skipped=False.
                resp1 = await client.post(
                    "/v1/ingest",
                    json={
                        "source_uri": uri,
                        "title": "API Guide v1",
                        "content": content_v1,
                        "doc_type": "markdown",
                        "metadata": {"run_id": run_id, "category": "api_test"},
                    },
                )
                assert resp1.status_code == 200
                body1 = resp1.json()
                assert body1["source_uri"] == uri
                assert body1["skipped"] is False
                assert body1["chunk_count"] >= 2

                # Repeat unchanged document skips chunking, embedding, and upsert.
                resp_skip = await client.post(
                    "/v1/ingest",
                    json={
                        "source_uri": uri,
                        "title": "API Guide v1",
                        "content": content_v1,
                        "doc_type": "markdown",
                        "metadata": {"run_id": run_id, "category": "api_test"},
                    },
                )
                assert resp_skip.status_code == 200
                body_skip = resp_skip.json()
                assert body_skip["skipped"] is True
                assert body_skip["chunk_count"] == 0
                assert body_skip["document_id"] == body1["document_id"]

                # Updated content re-ingests with same canonical document ID.
                content_v2 = (
                    f"# API Integration Guide {unique_token} v2\n\n"
                    f"## Updated Section\n\nUpdated body referencing {unique_token} twice "
                    f"for lexical ranking verification of {unique_token}.\n"
                )
                resp2 = await client.post(
                    "/v1/ingest",
                    json={
                        "source_uri": uri,
                        "title": "API Guide v2",
                        "content": content_v2,
                        "doc_type": "markdown",
                        "metadata": {"run_id": run_id, "category": "api_test"},
                    },
                )
                assert resp2.status_code == 200
                body2 = resp2.json()
                assert body2["skipped"] is False
                assert body2["chunk_count"] >= 1
                assert body2["document_id"] == body1["document_id"]

                # Search returns ranked candidates filtered to run_id.
                search_resp = await client.post(
                    "/v1/search",
                    json={
                        "query": f"lexical ranking {unique_token}",
                        "top_k": 5,
                        "alpha": 0.5,
                        "ef_search": 100,
                        "metadata_filter": {"run_id": run_id, "category": "api_test"},
                    },
                )
                assert search_resp.status_code == 200
                search_body = search_resp.json()
                assert search_body["duration_ms"] >= 0.0
                assert search_body["ef_search"] == 100
                assert search_body["alpha"] == 0.5
                assert search_body["candidate_k"] == 20
                assert len(search_body["results"]) >= 1
                top_hit = search_body["results"][0]
                assert top_hit["document_id"] == body1["document_id"]
                assert unique_token in top_hit["content"]
                assert top_hit["rrf_score"] > 0.0

                # Empty and whitespace-only queries return HTTP 422.
                empty_resp = await client.post("/v1/search", json={"query": ""})
                assert empty_resp.status_code == 422
                ws_resp = await client.post("/v1/search", json={"query": "   "})
                assert ws_resp.status_code == 422

                # Empty document content returns HTTP 422.
                empty_doc = await client.post(
                    "/v1/ingest",
                    json={
                        "source_uri": f"test://m1-api/{run_id}/empty.md",
                        "title": "Empty",
                        "content": "   \n  ",
                    },
                )
                assert empty_doc.status_code == 422
        finally:
            async with pool.acquire() as conn:
                await conn.execute(
                    "DELETE FROM documents WHERE source_uri LIKE $1",
                    f"test://m1-api/{run_id}/%",
                )
