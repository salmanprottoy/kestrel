"""Unit tests for domain models, abstention invariants, and hexagonal boundaries."""

from __future__ import annotations

import ast
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from kestrel.domain import (
    AbstentionReason,
    Chunk,
    Citation,
    DocType,
    Document,
    GroundedResponse,
    LLMPort,
    RerankerPort,
    RetrievedCandidate,
    VectorStorePort,
)

FORBIDDEN_DOMAIN_PREFIXES = (
    "kestrel.adapters",
    "kestrel.entrypoints",
    "fastapi",
    "fastmcp",
    "langgraph",
    "sqlalchemy",
    "asyncpg",
)


def test_hexagonal_domain_has_no_forbidden_imports() -> None:
    """Assert kestrel.domain never imports adapters, entrypoints, or infra frameworks."""
    domain_dir = Path(__file__).resolve().parents[2] / "src" / "kestrel" / "domain"
    py_files = sorted(domain_dir.glob("*.py"))
    assert py_files, f"No Python files found in {domain_dir}"

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(FORBIDDEN_DOMAIN_PREFIXES):
                        violations.append(f"{path.name}: import {alias.name}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module is not None
                and node.module.startswith(FORBIDDEN_DOMAIN_PREFIXES)
            ):
                violations.append(f"{path.name}: from {node.module} import ...")

    assert not violations, f"Hexagonal boundary violations: {violations}"


def test_document_and_chunk_models() -> None:
    doc = Document(
        source_uri="docs/architecture.md",
        title="Architecture",
        doc_type=DocType.MARKDOWN,
        content_hash="sha256:abc123",
    )
    chunk = Chunk(
        document_id=doc.id,
        chunk_index=0,
        content="PostgreSQL stores vectors as halfvec(1536).",
        token_count=8,
        metadata={"h1": "Storage"},
    )
    assert doc.doc_type == "markdown"
    assert chunk.document_id == doc.id

    with pytest.raises(ValidationError):
        Chunk(document_id=doc.id, chunk_index=0, content="bad", token_count=0)


def test_grounded_response_invariants() -> None:
    citation = Citation(
        chunk_id=1,
        document_id=uuid4(),
        source_uri="docs/architecture.md",
        excerpt="halfvec reduces index RAM by 50%.",
        rrf_score=0.032,
    )
    valid_grounded = GroundedResponse(
        answer="halfvec cuts index RAM in half.",
        grounded=True,
        citations=[citation],
    )
    assert valid_grounded.grounded is True
    assert valid_grounded.abstention_reason is None

    # Grounded response without citations is rejected.
    with pytest.raises(ValidationError, match="at least one citation"):
        GroundedResponse(answer="Unsupported claim.", grounded=True, citations=[])

    # Grounded response with abstention_reason is rejected.
    with pytest.raises(ValidationError, match="must not set abstention_reason"):
        GroundedResponse(
            answer="Contradictory.",
            grounded=True,
            citations=[citation],
            abstention_reason=AbstentionReason.NO_CANDIDATES,
        )

    # Abstained response without abstention_reason is rejected.
    with pytest.raises(ValidationError, match="must set abstention_reason"):
        GroundedResponse(answer="I don't know.", grounded=False)

    valid_abstained = GroundedResponse(
        answer="Insufficient evidence in the knowledge base.",
        grounded=False,
        abstention_reason=AbstentionReason.INSUFFICIENT_EVIDENCE,
    )
    assert valid_abstained.grounded is False


def test_candidate_and_ports_exist() -> None:
    candidate = RetrievedCandidate(
        chunk_id=42,
        document_id=uuid4(),
        content="RRF fuses semantic and lexical rankings.",
        rrf_score=0.029,
    )
    assert candidate.rrf_score > 0
    assert VectorStorePort is not None
    assert LLMPort is not None
    assert RerankerPort is not None
