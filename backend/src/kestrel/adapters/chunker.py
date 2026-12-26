"""Deterministic structural chunker for Markdown, structured PDF, and prose."""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass
from typing import Any

from kestrel.domain.models import Chunk, DocType, Document

_TOKEN_RE = re.compile(r"\w+|[^\w\s]+", re.UNICODE)
_WORD_RE = re.compile(r"\S+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_ATX_HEADING_RE = re.compile(r"^ {0,3}(#{1,3})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class ChunkerConfig:
    """Configuration controlling chunk sizing, overlap, and minimum size."""

    chunk_size_tokens: int = 350
    chunk_overlap_tokens: int = 50
    min_chunk_tokens: int = 1

    def __post_init__(self) -> None:
        if self.chunk_size_tokens < 1:
            raise ValueError("chunk_size_tokens must be >= 1.")
        if self.chunk_overlap_tokens < 0:
            raise ValueError("chunk_overlap_tokens must be >= 0.")
        if self.chunk_overlap_tokens >= self.chunk_size_tokens:
            raise ValueError("chunk_overlap_tokens must be < chunk_size_tokens.")
        if self.min_chunk_tokens < 1:
            raise ValueError("min_chunk_tokens must be >= 1.")


def compute_content_hash(content: str, doc_type: DocType) -> str:
    """Compute a deterministic SHA-256 content hash scoped by document type."""
    payload = f"{doc_type.value}:{content}".encode()
    digest = hashlib.sha256(payload).hexdigest()
    return f"sha256:{digest}"


def estimate_token_count(text: str) -> int:
    """Deterministically estimate token count using word/punctuation segmentation."""
    if not text or not text.strip():
        return 0
    return max(1, len(_TOKEN_RE.findall(text)))


def _fence_close_matches(line: str, fence_char: str, fence_len: int) -> bool:
    pattern = rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$"
    return re.match(pattern, line) is not None


def _open_fence(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    marker, info = match.group(1), match.group(2)
    fence_char = marker[0]
    if fence_char == "`" and "`" in info:
        return None
    return fence_char, len(marker)


def _tail_overlap(text: str, overlap_tokens: int) -> str:
    """Extract a trailing overlap slice aligned on whitespace boundaries."""
    if overlap_tokens <= 0 or not text.strip():
        return ""
    words = list(_WORD_RE.finditer(text))
    if not words:
        return ""
    selected: list[re.Match[str]] = []
    used = 0
    for match in reversed(words):
        word_tokens = estimate_token_count(match.group(0))
        if used + word_tokens > overlap_tokens:
            break
        selected.append(match)
        used += word_tokens
    if not selected:
        return ""
    return text[selected[-1].start() :].strip()


def _parse_markdown_sections(content: str) -> list[tuple[dict[str, str], str]]:
    """Split Markdown on ATX H1-H3 headings while respecting fenced code blocks."""
    sections: list[tuple[dict[str, str], str]] = []
    headings: dict[str, str] = {}
    current_headings: dict[str, str] = {}
    buffer: list[str] = []
    has_body = False
    fence_char: str | None = None
    fence_len = 0

    for line in content.split("\n"):
        if fence_char is not None:
            buffer.append(line)
            has_body = True
            if _fence_close_matches(line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue

        opened = _open_fence(line)
        if opened is not None:
            fence_char, fence_len = opened
            buffer.append(line)
            has_body = True
            continue

        heading_match = _ATX_HEADING_RE.match(line)
        if heading_match is not None:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            if title:
                if has_body:
                    section_text = "\n".join(buffer).strip()
                    if section_text:
                        sections.append((dict(current_headings), section_text))
                buffer = [line]
                has_body = False

                headings[f"h{level}"] = title
                for deeper in range(level + 1, 4):
                    headings.pop(f"h{deeper}", None)
                current_headings = dict(headings)
                continue

        buffer.append(line)
        if line.strip():
            has_body = True

    if buffer:
        section_text = "\n".join(buffer).strip()
        if section_text:
            sections.append((dict(current_headings), section_text))

    return sections


@dataclass(frozen=True)
class _MarkdownBlock:
    text: str
    is_code_fence: bool


def _split_markdown_blocks(section_text: str) -> list[_MarkdownBlock]:
    """Group a Markdown section into prose paragraphs and intact fenced code blocks."""
    blocks: list[_MarkdownBlock] = []
    current_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    def flush_prose() -> None:
        if current_lines:
            text = "\n".join(current_lines).strip()
            if text:
                blocks.append(_MarkdownBlock(text=text, is_code_fence=False))
            current_lines.clear()

    for line in section_text.split("\n"):
        if fence_char is not None:
            current_lines.append(line)
            if _fence_close_matches(line, fence_char, fence_len):
                text = "\n".join(current_lines).strip()
                if text:
                    blocks.append(_MarkdownBlock(text=text, is_code_fence=True))
                current_lines.clear()
                fence_char = None
                fence_len = 0
            continue

        opened = _open_fence(line)
        if opened is not None:
            flush_prose()
            fence_char, fence_len = opened
            current_lines.append(line)
            continue

        if not line.strip():
            flush_prose()
        else:
            current_lines.append(line)

    if current_lines:
        text = "\n".join(current_lines).strip()
        if text:
            blocks.append(_MarkdownBlock(text=text, is_code_fence=fence_char is not None))

    return blocks


def _split_long_token(token: str, max_tokens: int) -> list[str]:
    """Split a single unbreakable whitespace-delimited token into bounded pieces."""
    pieces: list[str] = []
    current = ""
    for match in _TOKEN_RE.finditer(token):
        part = match.group(0)
        candidate = f"{current}{part}"
        if current and estimate_token_count(candidate) > max_tokens:
            pieces.append(current)
            current = part
        else:
            current = candidate
    if current:
        pieces.append(current)
    return pieces


class StructuralChunker:
    """Splits documents structurally while preserving hierarchy metadata and overlap."""

    def __init__(self, config: ChunkerConfig | None = None) -> None:
        self.config = config if config is not None else ChunkerConfig()

    def chunk_document(self, document: Document, content: str) -> list[Chunk]:
        """Chunk document content into deterministic, non-empty Chunk domain objects."""
        if not content or not content.strip():
            return []

        normalized = content.replace("\r\n", "\n").replace("\r", "\n")
        base_metadata = copy.deepcopy(document.metadata)

        if document.doc_type == DocType.MARKDOWN:
            raw_chunks = self._chunk_markdown(normalized, base_metadata)
        else:
            raw_chunks = self._chunk_paged_or_prose(normalized, base_metadata)

        chunks: list[Chunk] = []
        for index, (metadata, text) in enumerate(raw_chunks):
            cleaned = text.strip()
            if not cleaned:
                continue
            token_count = estimate_token_count(cleaned)
            if token_count < self.config.min_chunk_tokens:
                continue
            chunks.append(
                Chunk(
                    document_id=document.id,
                    chunk_index=index,
                    content=cleaned,
                    token_count=token_count,
                    metadata=metadata,
                )
            )

        # Ensure sequential chunk_index starting at 0 if any sub-threshold chunk was skipped.
        return [
            chunk.model_copy(update={"chunk_index": idx})
            for idx, chunk in enumerate(chunks)
        ]

    def _chunk_markdown(
        self,
        content: str,
        base_metadata: dict[str, Any],
    ) -> list[tuple[dict[str, Any], str]]:
        sections = _parse_markdown_sections(content)
        results: list[tuple[dict[str, Any], str]] = []

        for heading_meta, section_text in sections:
            merged_meta = copy.deepcopy(base_metadata)
            merged_meta.update(heading_meta)
            blocks = _split_markdown_blocks(section_text)
            section_chunks = self._pack_markdown_blocks(blocks)
            section_chunks = self._merge_small_chunks(section_chunks)
            for chunk_text in section_chunks:
                results.append((copy.deepcopy(merged_meta), chunk_text))

        return results

    def _chunk_paged_or_prose(
        self,
        content: str,
        base_metadata: dict[str, Any],
    ) -> list[tuple[dict[str, Any], str]]:
        raw_pages = content.split("\f")
        has_pages = len(raw_pages) > 1
        results: list[tuple[dict[str, Any], str]] = []

        for page_num, page_text in enumerate(raw_pages, start=1):
            cleaned_page = page_text.strip()
            if not cleaned_page:
                continue
            page_meta = copy.deepcopy(base_metadata)
            if has_pages:
                page_meta["page"] = page_num
            page_chunks = self._split_recursive(cleaned_page, level=0)
            page_chunks = self._merge_small_chunks(page_chunks)
            for chunk_text in page_chunks:
                results.append((copy.deepcopy(page_meta), chunk_text))

        return results

    def _pack_markdown_blocks(self, blocks: list[_MarkdownBlock]) -> list[str]:
        if not blocks:
            return []

        max_tokens = self.config.chunk_size_tokens
        overlap_tokens = self.config.chunk_overlap_tokens
        chunks: list[str] = []
        current = ""
        current_has_new_content = False

        def emit_current() -> str:
            nonlocal current, current_has_new_content
            emitted = current.strip()
            if emitted and current_has_new_content:
                chunks.append(emitted)
                current = ""
                current_has_new_content = False
                return emitted
            current = ""
            current_has_new_content = False
            return ""

        for block in blocks:
            block_tokens = estimate_token_count(block.text)

            if block_tokens > max_tokens:
                emitted = emit_current()
                sub_chunks = self._split_recursive(block.text, level=1)
                if emitted and sub_chunks and overlap_tokens > 0:
                    overlap = _tail_overlap(emitted, overlap_tokens)
                    if overlap:
                        candidate = f"{overlap}\n\n{sub_chunks[0]}"
                        if estimate_token_count(candidate) <= max_tokens:
                            sub_chunks[0] = candidate
                chunks.extend(sub_chunks)
                continue

            if not current:
                current = block.text
                current_has_new_content = True
                continue

            candidate = f"{current}\n\n{block.text}"
            if estimate_token_count(candidate) <= max_tokens:
                current = candidate
                current_has_new_content = True
                continue

            emitted = emit_current()
            overlap = _tail_overlap(emitted, overlap_tokens)
            if overlap:
                with_overlap = f"{overlap}\n\n{block.text}"
                if estimate_token_count(with_overlap) <= max_tokens:
                    current = with_overlap
                    current_has_new_content = True
                    continue
                if block.is_code_fence:
                    # Preserve fenced code block intact without dropping or splitting it.
                    current = block.text
                    current_has_new_content = True
                    continue
            current = block.text
            current_has_new_content = True

        emit_current()
        return chunks

    def _split_recursive(self, text: str, level: int) -> list[str]:
        """Split text recursively by paragraph, line, sentence, or word with overlap."""
        cleaned = text.strip()
        if not cleaned:
            return []

        max_tokens = self.config.chunk_size_tokens
        if estimate_token_count(cleaned) <= max_tokens:
            return [cleaned]

        if level == 0:
            parts = [p.strip() for p in re.split(r"\n{2,}", cleaned) if p.strip()]
            joiner = "\n\n"
        elif level == 1:
            parts = [p.strip() for p in cleaned.split("\n") if p.strip()]
            joiner = "\n"
        elif level == 2:
            parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
            joiner = " "
        elif level == 3:
            parts = [p for p in cleaned.split() if p]
            joiner = " "
        else:
            return _split_long_token(cleaned, max_tokens)

        if len(parts) <= 1:
            return self._split_recursive(cleaned, level=level + 1)

        return self._pack_parts_with_overlap(parts, joiner=joiner, next_level=level + 1)

    def _pack_parts_with_overlap(
        self,
        parts: list[str],
        *,
        joiner: str,
        next_level: int,
    ) -> list[str]:
        max_tokens = self.config.chunk_size_tokens
        overlap_tokens = self.config.chunk_overlap_tokens
        chunks: list[str] = []
        current = ""

        for part in parts:
            if estimate_token_count(part) > max_tokens:
                if current:
                    chunks.append(current.strip())
                    current = ""
                sub_chunks = self._split_recursive(part, level=next_level)
                chunks.extend(sub_chunks)
                continue

            if not current:
                current = part
                continue

            candidate = f"{current}{joiner}{part}"
            if estimate_token_count(candidate) <= max_tokens:
                current = candidate
                continue

            emitted = current.strip()
            chunks.append(emitted)
            overlap = _tail_overlap(emitted, overlap_tokens)
            if overlap:
                with_overlap = f"{overlap}{joiner}{part}"
                if estimate_token_count(with_overlap) <= max_tokens:
                    current = with_overlap
                    continue
            current = part

        if current.strip():
            chunks.append(current.strip())

        return chunks

    def _merge_small_chunks(self, chunks: list[str]) -> list[str]:
        min_tokens = self.config.min_chunk_tokens
        if min_tokens <= 1 or len(chunks) <= 1:
            return chunks

        max_tokens = self.config.chunk_size_tokens
        merged: list[str] = []
        for chunk in chunks:
            if (
                merged
                and estimate_token_count(chunk) < min_tokens
                and estimate_token_count(f"{merged[-1]}\n\n{chunk}") <= max_tokens
            ):
                merged[-1] = f"{merged[-1]}\n\n{chunk}"
            else:
                merged.append(chunk)
        return merged
