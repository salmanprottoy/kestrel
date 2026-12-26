"""Core domain entities, value objects, and abstention invariants."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class DocType(StrEnum):
    """Supported source document categories."""

    MARKDOWN = "markdown"
    STRUCTURED_PDF = "structured_pdf"
    PROSE = "prose"


class AbstentionReason(StrEnum):
    """Structured reasons why the agent declined to answer."""

    NO_CANDIDATES = "no_candidates"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    BELOW_CONFIDENCE_FLOOR = "below_confidence_floor"


class Document(BaseModel):
    """Indexed source document stored in the knowledge base."""

    id: UUID = Field(default_factory=uuid4)
    source_uri: str = Field(min_length=1)
    title: str = Field(min_length=1)
    doc_type: DocType
    content_hash: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Chunk(BaseModel):
    """Retrievable segment extracted from a Document."""

    id: int | None = None
    document_id: UUID
    chunk_index: int = Field(ge=0)
    content: str = Field(min_length=1)
    token_count: int = Field(gt=0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RetrievedCandidate(BaseModel):
    """Candidate chunk returned by hybrid semantic + lexical retrieval."""

    chunk_id: int
    document_id: UUID
    content: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    rrf_score: float = Field(ge=0.0)
    semantic_score: float | None = None
    lexical_score: float | None = None
    rerank_score: float | None = None


class Citation(BaseModel):
    """Exact chunk reference supporting a claim in a GroundedResponse."""

    chunk_id: int
    document_id: UUID
    source_uri: str | None = None
    excerpt: str = Field(min_length=1)
    rrf_score: float = Field(ge=0.0)


class GroundedResponse(BaseModel):
    """Answer produced by the corrective RAG workflow with grounding invariants."""

    answer: str
    grounded: bool
    citations: list[Citation] = Field(default_factory=list)
    abstention_reason: AbstentionReason | None = None
    attempts: int = Field(default=1, ge=1)
    degraded: bool = False
    trace_id: str | None = None

    @model_validator(mode="after")
    def _validate_grounding_invariants(self) -> GroundedResponse:
        if self.grounded:
            if not self.citations:
                raise ValueError("Grounded responses must include at least one citation.")
            if self.abstention_reason is not None:
                raise ValueError("Grounded responses must not set abstention_reason.")
        elif self.abstention_reason is None:
            raise ValueError("Abstained (grounded=False) responses must set abstention_reason.")
        return self
