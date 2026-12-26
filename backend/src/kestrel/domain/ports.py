"""Domain port protocols decoupled from concrete infrastructure adapters."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from kestrel.domain.models import Chunk, Document, GroundedResponse, RetrievedCandidate


@runtime_checkable
class VectorStorePort(Protocol):
    """Port for transactional document/chunk persistence and hybrid RRF search."""

    async def upsert_document(
        self,
        document: Document,
        chunks: Sequence[tuple[Chunk, Sequence[float]]],
    ) -> None:
        """Persist or update a document and its embedded chunks atomically."""
        ...

    async def hybrid_search(
        self,
        query: str,
        embedding: Sequence[float],
        *,
        top_k: int = 20,
        alpha: float = 0.5,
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
