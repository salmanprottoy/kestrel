"""Document ingestion use case with idempotent hashing and batched embeddings."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel

from kestrel.adapters.chunker import StructuralChunker, compute_content_hash
from kestrel.domain.models import DocType, Document
from kestrel.domain.ports import LLMPort, VectorStorePort


class IngestResult(BaseModel):
    """Outcome summary returned after attempting to ingest a document."""

    document_id: UUID
    source_uri: str
    chunk_count: int
    skipped: bool


class IngestService:
    """Orchestrates hash-based deduplication, chunking, embedding, and persistence."""

    def __init__(
        self,
        chunker: StructuralChunker,
        llm: LLMPort,
        vector_store: VectorStorePort,
        batch_size: int = 32,
    ) -> None:
        if isinstance(batch_size, bool) or batch_size < 1:
            raise ValueError(f"batch_size must be >= 1, got {batch_size!r}.")
        self._chunker = chunker
        self._llm = llm
        self._vector_store = vector_store
        self._batch_size = batch_size

    async def ingest_document(
        self,
        *,
        source_uri: str,
        title: str,
        content: str,
        doc_type: DocType = DocType.MARKDOWN,
        metadata: dict[str, Any] | None = None,
    ) -> IngestResult:
        """Ingest a document idempotently, skipping unchanged content hashes."""
        normalized_uri = source_uri.strip()
        normalized_title = title.strip()
        if not normalized_uri:
            raise ValueError("source_uri must not be empty.")
        if not normalized_title:
            raise ValueError("title must not be empty.")

        content_hash = compute_content_hash(content, doc_type)
        existing = await self._vector_store.get_document_by_uri(normalized_uri)
        if existing is not None and existing.content_hash == content_hash:
            return IngestResult(
                document_id=existing.id,
                source_uri=normalized_uri,
                chunk_count=0,
                skipped=True,
            )

        document = Document(
            source_uri=normalized_uri,
            title=normalized_title,
            doc_type=doc_type,
            content_hash=content_hash,
            metadata=dict(metadata) if metadata is not None else {},
        )
        chunks = self._chunker.chunk_document(document, content)
        if not chunks:
            raise ValueError("Document produced no non-empty chunks.")

        embeddings: list[list[float]] = []
        for start in range(0, len(chunks), self._batch_size):
            batch_texts = [chunk.content for chunk in chunks[start : start + self._batch_size]]
            batch_vectors = await self._llm.embed(batch_texts)
            if len(batch_vectors) != len(batch_texts):
                raise ValueError(
                    f"Embedding provider returned {len(batch_vectors)} vectors "
                    f"for {len(batch_texts)} chunks."
                )
            embeddings.extend(batch_vectors)

        persisted = await self._vector_store.upsert_document(
            document,
            list(zip(chunks, embeddings, strict=True)),
        )
        return IngestResult(
            document_id=persisted.id,
            source_uri=persisted.source_uri,
            chunk_count=len(chunks),
            skipped=False,
        )
