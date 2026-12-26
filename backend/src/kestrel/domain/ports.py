"""Domain port protocols decoupled from concrete infrastructure adapters."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from kestrel.domain.models import Chunk, Document, GroundedResponse, RetrievedCandidate


@runtime_checkable
class VectorStorePort(Protocol):
    """Port for transactional document/chunk persistence and hybrid RRF search."""

    async def get_document_by_uri(self, source_uri: str) -> Document | None:
        """Fetch an indexed document by its canonical source URI."""
        ...

    async def upsert_document(
        self,
        document: Document,
        chunks: Sequence[tuple[Chunk, Sequence[float]]],
    ) -> Document:
        """Persist or update a document and its embedded chunks atomically."""
        ...

    async def delete_document(self, source_uri: str) -> bool:
        """Delete a document (and cascading chunks) by URI; return True if deleted."""
        ...

    async def get_document_chunks(self, document_id: UUID) -> list[Chunk]:
        """Return all persisted chunks for a document ordered by chunk_index."""
        ...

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
        """Execute hybrid dense + lexical RRF retrieval with optional metadata filters."""
        ...


@runtime_checkable
class LLMPort(Protocol):
    """Port for embeddings, query reformulation, and cited answer generation."""

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Generate dense embedding vectors for one or more texts."""
        ...

    async def reformulate_query(self, query: str, attempt: int) -> str:
        """Rewrite a query to improve retrieval recall on a retry attempt."""
        ...

    async def generate_grounded_answer(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
    ) -> GroundedResponse:
        """Generate a cited answer strictly from untrusted retrieved candidates."""
        ...


@runtime_checkable
class RerankerPort(Protocol):
    """Optional cross-encoder reranking port gated by earned ablation thresholds."""

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedCandidate],
        *,
        top_k: int = 5,
        score_threshold: float = -5.0,
    ) -> list[RetrievedCandidate]:
        """Score and filter candidate chunks for precision."""
        ...
