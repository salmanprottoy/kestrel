"""Unit tests for StructuralChunker, content hashing, and token estimation."""

from __future__ import annotations

import pytest

from kestrel.adapters.chunker import (
    ChunkerConfig,
    StructuralChunker,
    compute_content_hash,
    estimate_token_count,
)
from kestrel.domain.models import DocType, Document


def _make_doc(
    doc_type: DocType = DocType.MARKDOWN,
    content: str = "placeholder",
    metadata: dict[str, object] | None = None,
) -> Document:
    return Document(
        source_uri=f"docs/sample.{doc_type.value}",
        title="Sample Document",
        doc_type=doc_type,
        content_hash=compute_content_hash(content, doc_type),
        metadata=metadata or {},
    )


def test_chunker_config_validation() -> None:
    cfg = ChunkerConfig()
    assert cfg.chunk_size_tokens == 350
    assert cfg.chunk_overlap_tokens == 50
    assert cfg.min_chunk_tokens == 1

    with pytest.raises(ValueError, match="chunk_size_tokens"):
        ChunkerConfig(chunk_size_tokens=0, chunk_overlap_tokens=0)

    with pytest.raises(ValueError, match="chunk_overlap_tokens"):
        ChunkerConfig(chunk_size_tokens=10, chunk_overlap_tokens=-1)

    with pytest.raises(ValueError, match="chunk_overlap_tokens"):
        ChunkerConfig(chunk_size_tokens=10, chunk_overlap_tokens=10)

    with pytest.raises(ValueError, match="chunk_overlap_tokens"):
        ChunkerConfig(chunk_size_tokens=10, chunk_overlap_tokens=15)

    with pytest.raises(ValueError, match="min_chunk_tokens"):
        ChunkerConfig(chunk_size_tokens=10, chunk_overlap_tokens=2, min_chunk_tokens=0)


def test_compute_content_hash_is_deterministic_and_scoped() -> None:
    text = "# Architecture\nUnified PostgreSQL vector and lexical retrieval."
    h1 = compute_content_hash(text, DocType.MARKDOWN)
    h2 = compute_content_hash(text, DocType.MARKDOWN)
    assert h1 == h2
    assert h1.startswith("sha256:")
    assert len(h1) == len("sha256:") + 64

    h_diff_type = compute_content_hash(text, DocType.PROSE)
    h_diff_content = compute_content_hash(text + " extra", DocType.MARKDOWN)
    assert h1 != h_diff_type
    assert h1 != h_diff_content


def test_estimate_token_count() -> None:
    assert estimate_token_count("") == 0
    assert estimate_token_count("   \n\t  ") == 0
    assert estimate_token_count("kestrel") >= 1
    assert estimate_token_count("PostgreSQL stores vectors as halfvec(1536).") >= 5
    # Deterministic across repeated calls.
    sample = "Hybrid RRF fuses HNSW semantic scores with GIN lexical ranks."
    assert estimate_token_count(sample) == estimate_token_count(sample)


def test_empty_and_whitespace_input_return_empty_list() -> None:
    chunker = StructuralChunker()
    for doc_type in (DocType.MARKDOWN, DocType.STRUCTURED_PDF, DocType.PROSE):
        doc = _make_doc(doc_type=doc_type)
        assert chunker.chunk_document(doc, "") == []
        assert chunker.chunk_document(doc, "   \n\t\f  ") == []


def test_markdown_heading_hierarchy_and_reset() -> None:
    markdown = """# Overview
Kestrel unifies vector and lexical retrieval in PostgreSQL.

## Storage
Uses halfvec(1536) with an HNSW index.

### Tuning
Set hnsw.ef_search to 100 for high recall.

## Retrieval
Executes reciprocal rank fusion in a single SQL CTE.

# Operations
Deploy on Kubernetes with Helm and Prometheus.
"""
    doc = _make_doc(
        doc_type=DocType.MARKDOWN,
        content=markdown,
        metadata={"source": "handbook", "acl": ["eng"]},
    )
    chunks = StructuralChunker().chunk_document(doc, markdown)

    assert len(chunks) == 5
    assert [c.chunk_index for c in chunks] == [0, 1, 2, 3, 4]
    assert all(c.token_count > 0 for c in chunks)
    assert all(c.content.strip() for c in chunks)

    # Check hierarchy tracking and level resets.
    assert chunks[0].metadata == {"source": "handbook", "acl": ["eng"], "h1": "Overview"}
    assert chunks[1].metadata == {
        "source": "handbook",
        "acl": ["eng"],
        "h1": "Overview",
        "h2": "Storage",
    }
    assert chunks[2].metadata == {
        "source": "handbook",
        "acl": ["eng"],
        "h1": "Overview",
        "h2": "Storage",
        "h3": "Tuning",
    }
    # New H2 clears h3 while keeping h1.
    assert chunks[3].metadata == {
        "source": "handbook",
        "acl": ["eng"],
        "h1": "Overview",
        "h2": "Retrieval",
    }
    assert "h3" not in chunks[3].metadata
    # New H1 clears h2 and h3.
    assert chunks[4].metadata == {"source": "handbook", "acl": ["eng"], "h1": "Operations"}
    assert "h2" not in chunks[4].metadata
    assert "h3" not in chunks[4].metadata

    # Document metadata is never mutated by chunking.
    assert "h1" not in doc.metadata


def test_markdown_heading_only_parent_propagates_to_child() -> None:
    markdown = """# Parent
## Child
Concrete body content beneath child heading.
"""
    doc = _make_doc(doc_type=DocType.MARKDOWN, content=markdown)
    chunks = StructuralChunker().chunk_document(doc, markdown)
    assert len(chunks) == 1
    assert chunks[0].metadata["h1"] == "Parent"
    assert chunks[0].metadata["h2"] == "Child"
    assert "Concrete body content" in chunks[0].content


def test_markdown_ignores_hashes_inside_fenced_code_blocks() -> None:
    markdown = """# Setup
Run these commands to bootstrap the local stack:

```bash
# Start PostgreSQL and observability containers
docker compose -f infra/docker-compose.yml up -d
## Run migrations
alembic upgrade head
```

~~~python
# Not a heading either
value = 42
~~~

Done configuring the environment.
"""
    doc = _make_doc(doc_type=DocType.MARKDOWN, content=markdown)
    chunks = StructuralChunker().chunk_document(doc, markdown)

    assert len(chunks) == 1
    assert chunks[0].metadata == {"h1": "Setup"}
    assert "# Start PostgreSQL and observability containers" in chunks[0].content
    assert "# Not a heading either" in chunks[0].content
    assert "Done configuring the environment." in chunks[0].content


def test_markdown_keeps_fenced_code_block_intact_when_it_fits() -> None:
    code_block = """```sql
SELECT id, content, metadata
FROM document_chunks
WHERE metadata @> '{"h1": "Storage"}'::jsonb
ORDER BY embedding <=> '[0.1, 0.2]'::halfvec
LIMIT 10;
```"""
    markdown = (
        "# Query\n"
        "Intro sentence one. Intro sentence two. Intro sentence three. Intro sentence four.\n\n"
        f"{code_block}\n\n"
        "Trailing explanation paragraph with several additional words for splitting."
    )
    doc = _make_doc(doc_type=DocType.MARKDOWN, content=markdown)
    cfg = ChunkerConfig(chunk_size_tokens=50, chunk_overlap_tokens=10)
    chunks = StructuralChunker(cfg).chunk_document(doc, markdown)

    assert len(chunks) >= 2
    assert any(code_block in c.content for c in chunks)
    assert all(c.metadata["h1"] == "Query" for c in chunks)


def test_markdown_oversized_section_splits_with_overlap() -> None:
    sentences = [
        f"Sentence {idx} describes hybrid retrieval ranking step {idx} cleanly."
        for idx in range(1, 20)
    ]
    markdown = "# Long Section\n" + "\n\n".join(sentences)
    doc = _make_doc(doc_type=DocType.MARKDOWN, content=markdown)
    cfg = ChunkerConfig(chunk_size_tokens=45, chunk_overlap_tokens=12)
    chunks = StructuralChunker(cfg).chunk_document(doc, markdown)

    assert len(chunks) >= 3
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.token_count <= cfg.chunk_size_tokens for c in chunks)
    assert all(c.metadata["h1"] == "Long Section" for c in chunks)

    # Confirm actual token overlap between consecutive chunks.
    has_overlap = False
    for prev, curr in zip(chunks, chunks[1:], strict=False):
        prev_tail_words = set(prev.content.split()[-8:])
        curr_head_words = set(curr.content.split()[:12])
        if prev_tail_words & curr_head_words:
            has_overlap = True
            break
    assert has_overlap

    # Determinism check.
    chunks_second = StructuralChunker(cfg).chunk_document(doc, markdown)
    assert [(c.chunk_index, c.content, c.token_count, c.metadata) for c in chunks] == [
        (c.chunk_index, c.content, c.token_count, c.metadata) for c in chunks_second
    ]


def test_structured_pdf_form_feed_page_splitting_and_metadata() -> None:
    pdf_text = (
        "Page one summary about PostgreSQL pgvector indexing.\f"
        "Page two discusses HNSW memory efficiency with halfvec.\f"
        "   \f"
        "Page four covers OpenTelemetry GenAI tracing spans."
    )
    doc = _make_doc(
        doc_type=DocType.STRUCTURED_PDF,
        content=pdf_text,
        metadata={"author": "kestrel", "doc_version": 1},
    )
    chunks = StructuralChunker().chunk_document(doc, pdf_text)

    assert len(chunks) == 3
    assert [c.chunk_index for c in chunks] == [0, 1, 2]
    assert [c.metadata["page"] for c in chunks] == [1, 2, 4]
    assert all(c.metadata["author"] == "kestrel" for c in chunks)
    assert all(c.metadata["doc_version"] == 1 for c in chunks)


def test_prose_splitting_without_page_breaks_preserves_metadata() -> None:
    paragraphs = [
        f"Paragraph {idx} explains evaluation gates and abstention behavior in detail."
        for idx in range(1, 10)
    ]
    prose = "\n\n".join(paragraphs)
    doc = _make_doc(
        doc_type=DocType.PROSE,
        content=prose,
        metadata={"category": "guide"},
    )
    cfg = ChunkerConfig(chunk_size_tokens=35, chunk_overlap_tokens=8)
    chunks = StructuralChunker(cfg).chunk_document(doc, prose)

    assert len(chunks) >= 3
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.token_count <= cfg.chunk_size_tokens for c in chunks)
    assert all(c.metadata == {"category": "guide"} for c in chunks)
    assert all("page" not in c.metadata for c in chunks)


def test_prose_with_form_feed_records_page_metadata() -> None:
    prose = "First segment text.\fSecond segment text."
    doc = _make_doc(doc_type=DocType.PROSE, content=prose, metadata={"k": "v"})
    chunks = StructuralChunker().chunk_document(doc, prose)

    assert len(chunks) == 2
    assert chunks[0].metadata == {"k": "v", "page": 1}
    assert chunks[1].metadata == {"k": "v", "page": 2}


def test_min_chunk_tokens_filtering_and_reindexing() -> None:
    markdown = """# Short
Hi.

# Substantial
This section contains enough words and punctuation tokens to comfortably pass the threshold.
"""
    doc = _make_doc(doc_type=DocType.MARKDOWN, content=markdown)
    cfg = ChunkerConfig(chunk_size_tokens=100, chunk_overlap_tokens=10, min_chunk_tokens=8)
    chunks = StructuralChunker(cfg).chunk_document(doc, markdown)

    assert len(chunks) == 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].token_count >= 8
    assert chunks[0].metadata["h1"] == "Substantial"


def test_oversized_single_line_and_unbreakable_word_terminate_safely() -> None:
    long_sentence = " ".join(["token"] * 60)
    doc = _make_doc(doc_type=DocType.PROSE, content=long_sentence)
    cfg = ChunkerConfig(chunk_size_tokens=12, chunk_overlap_tokens=3)
    chunks = StructuralChunker(cfg).chunk_document(doc, long_sentence)

    assert len(chunks) >= 5
    assert all(1 <= c.token_count <= cfg.chunk_size_tokens for c in chunks)

    unbreakable = "a/b/c/d/e/f/g/h/i/j/k/l/m/n/o/p/q/r/s/t"
    doc2 = _make_doc(doc_type=DocType.PROSE, content=unbreakable)
    chunks2 = StructuralChunker(cfg).chunk_document(doc2, unbreakable)
    assert len(chunks2) >= 2
    assert all(1 <= c.token_count <= cfg.chunk_size_tokens for c in chunks2)
