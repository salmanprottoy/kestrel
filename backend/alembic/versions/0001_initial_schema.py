"""Initial pgvector schema with halfvec embeddings, FTS, and concurrent indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-26 00:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    op.execute(
        """
        CREATE TABLE documents (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            source_uri      TEXT NOT NULL UNIQUE,
            title           TEXT NOT NULL,
            doc_type        TEXT NOT NULL CHECK (
                                doc_type IN ('markdown', 'structured_pdf', 'prose')
                            ),
            content_hash    TEXT NOT NULL,
            metadata        JSONB NOT NULL DEFAULT '{}',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE document_chunks (
            id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            chunk_index     INTEGER NOT NULL,
            content         TEXT NOT NULL,
            token_count     INTEGER NOT NULL CHECK (token_count > 0),
            search_vector   TSVECTOR GENERATED ALWAYS AS (
                                setweight(
                                    to_tsvector('english', coalesce(metadata->>'h1', '')),
                                    'A'
                                ) ||
                                setweight(to_tsvector('english', content), 'B')
                            ) STORED,
            embedding       HALFVEC(1536) NOT NULL,
            metadata        JSONB NOT NULL DEFAULT '{}',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (document_id, chunk_index)
        );
        """
    )

    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_chunks_doc_id "
            "ON document_chunks (document_id);"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_chunks_metadata_gin "
            "ON document_chunks USING gin (metadata);"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_chunks_fts_gin "
            "ON document_chunks USING gin (search_vector);"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_chunks_embedding_hnsw "
            "ON document_chunks USING hnsw (embedding halfvec_cosine_ops) "
            "WITH (m = 16, ef_construction = 64);"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_chunks_embedding_hnsw;")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_chunks_fts_gin;")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_chunks_metadata_gin;")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_chunks_doc_id;")

    op.execute("DROP TABLE IF EXISTS document_chunks;")
    op.execute("DROP TABLE IF EXISTS documents;")
