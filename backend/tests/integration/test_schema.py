"""Integration tests verifying the initial PostgreSQL + pgvector schema."""

from __future__ import annotations

import os

import asyncpg

DEFAULT_DATABASE_URL = "postgresql://kestrel:kestrel@localhost:5432/kestrel"


def _asyncpg_dsn() -> str:
    url = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return url


async def test_pgvector_schema_and_indexes() -> None:
    conn = await asyncpg.connect(_asyncpg_dsn())
    try:
        ext_version = await conn.fetchval(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        )
        assert ext_version is not None, "pgvector extension must be installed"

        tables = {
            row["tablename"]
            for row in await conn.fetch(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            )
        }
        assert {"documents", "document_chunks"}.issubset(tables)

        col_types = {
            row["attname"]: row["formatted_type"]
            for row in await conn.fetch(
                """
                SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS formatted_type
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relname = 'document_chunks'
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                """
            )
        }
        assert col_types["embedding"] == "halfvec(1536)"
        assert col_types["search_vector"] == "tsvector"

        index_methods = {
            row["indexname"]: row["amname"]
            for row in await conn.fetch(
                """
                SELECT ci.relname AS indexname, am.amname
                FROM pg_index i
                JOIN pg_class ct ON ct.oid = i.indrelid
                JOIN pg_class ci ON ci.oid = i.indexrelid
                JOIN pg_am am ON am.oid = ci.relam
                JOIN pg_namespace n ON n.oid = ct.relnamespace
                WHERE n.nspname = 'public'
                  AND ct.relname = 'document_chunks'
                """
            )
        }
        assert index_methods.get("idx_chunks_doc_id") == "btree"
        assert index_methods.get("idx_chunks_metadata_gin") == "gin"
        assert index_methods.get("idx_chunks_fts_gin") == "gin"
        assert index_methods.get("idx_chunks_embedding_hnsw") == "hnsw"
    finally:
        await conn.close()
