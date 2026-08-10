from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from math import ceil
from pathlib import Path
import re
from typing import Iterable

import yaml

from .models import ChunkFragment, KnowledgeChunk, KnowledgeDocument


# This is a conservative estimator, not a provider tokenizer.  Long unbroken
# runs are handled separately so URLs and Base64 strings cannot bypass limits.
TOKEN_PATTERN = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\s]")
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
MAX_UNBROKEN_TOKEN_CHARS = 256


@dataclass(frozen=True)
class _MarkdownBlock:
    section_path: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class _TextSegment:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class _TextPiece:
    section_path: str
    text: str
    start: int
    end: int
    segments: tuple[_TextSegment, ...] = ()
    allow_overlap: bool = True


def load_markdown_documents(
    paths: Iterable[Path], *, source_root: Path | None = None
) -> list[KnowledgeDocument]:
    documents: list[KnowledgeDocument] = []
    for path in sorted(paths):
        raw = path.read_text(encoding="utf-8")
        if not raw.strip():
            continue
        metadata, body_raw, body_offset = _split_front_matter(raw)
        leading = len(body_raw) - len(body_raw.lstrip())
        body = body_raw.strip()
        body_offset += leading
        resolved_path = path.resolve()
        if source_root:
            resolved_root = source_root.resolve()
            try:
                rel = resolved_path.relative_to(resolved_root)
            except ValueError as exc:
                raise ValueError(
                    f"Knowledge source '{resolved_path}' is outside controlled source root "
                    f"'{resolved_root}'"
                ) from exc
            source_uri = rel.as_posix()
            document_id = sha256(rel.as_posix().encode("utf-8")).hexdigest()[:20]
        else:
            # Library callers without a controlled root get an opaque,
            # content-versioned URI instead of a host-specific file path.
            source_id = sha256(f"{path.name}\0{raw}".encode("utf-8")).hexdigest()[:20]
            source_uri = f"external/{source_id}/{path.name}"
            document_id = source_id
        documents.append(
            KnowledgeDocument(
                document_id=document_id,
                title=_document_title(body, path.stem),
                body=body,
                source_uri=source_uri,
                source_version=sha256(raw.encode("utf-8")).hexdigest(),
                product_type=_optional_text(metadata.get("product_type")),
                tags=[str(item) for item in metadata.get("tags", []) if str(item).strip()],
                body_offset=body_offset,
            )
        )
    return documents


def expand_markdown_sources(source: Path) -> list[Path]:
    if source.is_file() and source.suffix.lower() == ".md":
        return [source]
    if source.is_dir():
        return [path for path in source.rglob("*.md") if path.is_file()]
    raise ValueError(f"Knowledge source does not exist or is not Markdown: {source}")


def chunk_document(
    document: KnowledgeDocument,
    *,
    token_limit: int = 420,
    overlap_tokens: int = 48,
    merge_sections: bool = False,
) -> list[KnowledgeChunk]:
    if token_limit <= 0:
        raise ValueError("token_limit must be positive")
    if overlap_tokens < 0:
        raise ValueError("overlap_tokens must be non-negative")

    chunks: list[KnowledgeChunk] = []
    content_parts: list[_TextPiece] = []
    current_section = ""
    current_tokens = 0
    pending_overlap = False
    piece_limit = max(1, token_limit - overlap_tokens)

    def reset() -> None:
        nonlocal content_parts, current_tokens, pending_overlap
        content_parts = []
        current_tokens = 0
        pending_overlap = False

    def flush(*, overlap: bool) -> None:
        nonlocal content_parts, current_tokens, pending_overlap
        # A pending tail is only a seed for the next same-section chunk; it is
        # never emitted as a standalone citation.
        if not content_parts or pending_overlap:
            reset()
            return
        content = "\n\n".join(part.text for part in content_parts)
        if not content.strip():
            reset()
            return
        fragments: list[ChunkFragment] = []
        content_cursor = 0
        for part_index, part in enumerate(content_parts):
            if part_index:
                content_cursor += 2  # The exact ``\n\n`` joiner in ``content``.
            segments = part.segments or (_TextSegment(part.text, part.start, part.end),)
            part_cursor = 0
            for segment_index, segment in enumerate(segments):
                if segment_index:
                    part_cursor += 1  # Table pieces join source segments with ``\n``.
                content_start = content_cursor + part_cursor
                content_end = content_start + len(segment.text)
                fragments.append(
                    ChunkFragment(
                        section_path=part.section_path,
                        content_span=(content_start, content_end),
                        source_span=(
                            segment.start + document.body_offset,
                            segment.end + document.body_offset,
                        ),
                    )
                )
                part_cursor += len(segment.text)
            content_cursor += len(part.text)
        section_paths = list(
            dict.fromkeys(fragment.section_path for fragment in fragments if fragment.section_path)
        )
        embedding_text = _embedding_text(document.title, section_paths, content, token_limit)
        chunks.append(
            KnowledgeChunk(
                chunk_id=f"{document.document_id}:{len(chunks) + 1}",
                document_id=document.document_id,
                chunk_no=len(chunks) + 1,
                title=document.title,
                content=content,
                source_uri=document.source_uri,
                source_version=document.source_version,
                product_type=document.product_type,
                tags=document.tags,
                fragments=fragments,
                embedding_text=embedding_text,
            )
        )
        if overlap and overlap_tokens:
            tail = _tail_piece(content_parts[-1], overlap_tokens)
            content_parts = [tail] if tail else []
            current_tokens = token_count(tail.text) if tail else 0
            pending_overlap = bool(tail)
        else:
            reset()

    for block in _markdown_blocks(document.body):
        for piece in _split_long_block(block, piece_limit):
            if content_parts and not pending_overlap and not merge_sections:
                if piece.section_path != current_section:
                    flush(overlap=False)
            piece_tokens = token_count(piece.text)
            if content_parts and current_tokens + piece_tokens > token_limit:
                flush(overlap=piece.section_path == current_section and piece.allow_overlap)
            content_parts.append(piece)
            current_tokens += piece_tokens
            current_section = piece.section_path
            pending_overlap = False
    flush(overlap=False)
    return chunks


def token_count(text: str) -> int:
    return sum(_token_cost(match.group()) for match in TOKEN_PATTERN.finditer(text))


def _token_cost(token: str) -> int:
    if re.fullmatch(r"[A-Za-z0-9_]+", token):
        # A conservative estimate for provider tokenizers: long ASCII runs
        # are never allowed to count as one token.
        return max(1, ceil(len(token) / 4))
    return 1


def _split_front_matter(raw: str) -> tuple[dict[str, object], str, int]:
    if not raw.startswith("---\n"):
        return {}, raw, 0
    closing = raw.find("\n---\n", 4)
    if closing < 0:
        return {}, raw, 0
    metadata = yaml.safe_load(raw[4:closing]) or {}
    if not isinstance(metadata, dict):
        raise ValueError("Markdown front matter must be a mapping")
    body_start = closing + 5
    return metadata, raw[body_start:], body_start


def _markdown_blocks(body: str) -> list[_MarkdownBlock]:
    headings: list[str] = []
    blocks: list[_MarkdownBlock] = []
    paragraph_start: int | None = None
    paragraph_end = 0
    in_code_block = False

    def flush_paragraph() -> None:
        nonlocal paragraph_start, paragraph_end
        if paragraph_start is None:
            return
        raw_text = body[paragraph_start:paragraph_end]
        if raw_text.strip():
            left = len(raw_text) - len(raw_text.lstrip())
            right = len(raw_text.rstrip())
            start = paragraph_start + left
            end = paragraph_start + right
            blocks.append(_MarkdownBlock(" > ".join(headings), body[start:end], start, end))
        paragraph_start = None

    offset = 0
    for line in body.splitlines(keepends=True):
        line_text = line.rstrip("\r\n")
        heading = HEADING_PATTERN.match(line_text)
        if line_text.strip().startswith("```"):
            if paragraph_start is None:
                paragraph_start = offset
            paragraph_end = offset + len(line_text)
            in_code_block = not in_code_block
        elif heading and not in_code_block:
            flush_paragraph()
            level = len(heading.group(1))
            headings = headings[: level - 1]
            headings.append(heading.group(2).strip())
        elif not line_text.strip() and not in_code_block:
            flush_paragraph()
        else:
            if paragraph_start is None:
                paragraph_start = offset
            paragraph_end = offset + len(line_text)
        offset += len(line)
    flush_paragraph()
    return blocks or [_MarkdownBlock("", body, 0, len(body))]


def _split_long_block(block: _MarkdownBlock, token_limit: int) -> list[_TextPiece]:
    text = block.text
    if _looks_like_markdown_table(text) and token_count(text) > token_limit:
        return _split_markdown_table(block, token_limit)
    if not _needs_split(text, token_limit):
        return [_TextPiece(block.section_path, text, block.start, block.end)]

    pieces: list[_TextPiece] = []
    current: list[tuple[int, int]] = []
    current_tokens = 0
    for start, end in _sentence_segments(text):
        segment = text[start:end]
        segment_tokens = token_count(segment)
        if _needs_split(segment, token_limit):
            if current:
                pieces.append(_piece_from_ranges(block, text, current))
                current, current_tokens = [], 0
            pieces.extend(_split_oversized_segment(block, text, start, end, token_limit))
            continue
        if current and current_tokens + segment_tokens > token_limit:
            pieces.append(_piece_from_ranges(block, text, current))
            current, current_tokens = [], 0
        current.append((start, end))
        current_tokens += segment_tokens
    if current:
        pieces.append(_piece_from_ranges(block, text, current))
    return pieces


def _looks_like_markdown_table(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 3 or "|" not in lines[0] or "|" not in lines[1]:
        return False
    return bool(re.fullmatch(r"\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)+\|?\s*", lines[1]))


def _split_markdown_table(block: _MarkdownBlock, token_limit: int) -> list[_TextPiece]:
    lines: list[tuple[int, int]] = []
    offset = 0
    for line in block.text.splitlines(keepends=True):
        line_text = line.rstrip("\r\n")
        if line_text.strip():
            lines.append((offset, offset + len(line_text)))
        offset += len(line)
    if len(lines) < 3:
        return [_TextPiece(block.section_path, block.text, block.start, block.end)]

    header_ranges = lines[:2]
    header_text = "\n".join(block.text[start:end] for start, end in header_ranges)
    header_tokens = token_count(header_text)
    if header_tokens >= token_limit:
        # An oversized header cannot be repeated safely; use the generic
        # conservative splitter as the final fallback.
        return _hard_split_range(block, block.text, 0, len(block.text), token_limit)

    pieces: list[_TextPiece] = []
    current_rows: list[tuple[int, int]] = []
    current_tokens = header_tokens
    for row in lines[2:]:
        row_tokens = token_count(block.text[row[0] : row[1]])
        if current_rows and current_tokens + row_tokens > token_limit:
            pieces.append(_table_piece(block, header_ranges, current_rows))
            current_rows, current_tokens = [], header_tokens
        if not current_rows and current_tokens + row_tokens > token_limit:
            pieces.extend(_hard_split_range(block, block.text, row[0], row[1], token_limit))
            continue
        current_rows.append(row)
        current_tokens += row_tokens
    if current_rows:
        pieces.append(_table_piece(block, header_ranges, current_rows))
    return pieces


def _table_piece(
    block: _MarkdownBlock,
    header_ranges: list[tuple[int, int]],
    row_ranges: list[tuple[int, int]],
) -> _TextPiece:
    ranges = [*header_ranges, *row_ranges]
    text = "\n".join(block.text[start:end] for start, end in ranges)
    segments = tuple(
        _TextSegment(block.text[start:end], block.start + start, block.start + end)
        for start, end in ranges
    )
    return _TextPiece(
        block.section_path,
        text,
        block.start + ranges[0][0],
        block.start + ranges[-1][1],
        segments=segments,
        allow_overlap=False,
    )


def _sentence_segments(text: str) -> list[tuple[int, int]]:
    segments: list[tuple[int, int]] = []
    start = 0
    for index, char in enumerate(text):
        if char in "。！？.!?;；\n":
            end = index + 1
            if text[start:end].strip():
                segments.append((start, end))
            start = end
    if start < len(text) and text[start:].strip():
        segments.append((start, len(text)))
    return segments or [(0, len(text))]


def _split_oversized_segment(
    block: _MarkdownBlock, text: str, start: int, end: int, token_limit: int
) -> list[_TextPiece]:
    ranges: list[tuple[int, int]] = []
    clause_start = start
    for index in range(start, end):
        if text[index] in "，；、,;":
            ranges.append((clause_start, index + 1))
            clause_start = index + 1
    if clause_start < end:
        ranges.append((clause_start, end))

    pieces: list[_TextPiece] = []
    current: list[tuple[int, int]] = []
    current_tokens = 0
    for clause_start, clause_end in ranges or [(start, end)]:
        clause = text[clause_start:clause_end]
        clause_tokens = token_count(clause)
        if _needs_split(clause, token_limit):
            if current:
                pieces.append(_piece_from_ranges(block, text, current))
                current, current_tokens = [], 0
            pieces.extend(_hard_split_range(block, text, clause_start, clause_end, token_limit))
            continue
        if current and current_tokens + clause_tokens > token_limit:
            pieces.append(_piece_from_ranges(block, text, current))
            current, current_tokens = [], 0
        current.append((clause_start, clause_end))
        current_tokens += clause_tokens
    if current:
        pieces.append(_piece_from_ranges(block, text, current))
    return pieces


def _hard_split_range(
    block: _MarkdownBlock, text: str, start: int, end: int, token_limit: int
) -> list[_TextPiece]:
    tokens = list(TOKEN_PATTERN.finditer(text[start:end]))
    if not tokens:
        return []
    pieces: list[_TextPiece] = []
    pos = 0
    while pos < len(tokens):
        oversized = next(
            (index for index in range(pos, len(tokens)) if len(tokens[index].group()) > MAX_UNBROKEN_TOKEN_CHARS),
            None,
        )
        if oversized is not None and oversized > pos:
            end_pos = min(pos + token_limit, oversized)
            piece_start = start + tokens[pos].start()
            piece_end = start + tokens[end_pos - 1].end()
            pieces.append(
                _TextPiece(block.section_path, text[piece_start:piece_end], piece_start, piece_end)
            )
            pos = end_pos
            continue
        token = tokens[pos]
        if len(token.group()) > MAX_UNBROKEN_TOKEN_CHARS:
            token_start = start + token.start()
            token_end = start + token.end()
            char_step = token_limit * 4
            for char_start in range(token_start, token_end, char_step):
                char_end = min(char_start + char_step, token_end)
                pieces.append(
                    _TextPiece(block.section_path, text[char_start:char_end], char_start, char_end)
                )
            pos += 1
            continue
        end_pos = pos
        budget = 0
        while end_pos < len(tokens):
            cost = _token_cost(tokens[end_pos].group())
            if end_pos > pos and budget + cost > token_limit:
                break
            budget += cost
            end_pos += 1
        piece_start = start + tokens[pos].start()
        piece_end = start + tokens[end_pos - 1].end()
        pieces.append(
            _TextPiece(block.section_path, text[piece_start:piece_end], piece_start, piece_end)
        )
        pos = end_pos
    return pieces


def _piece_from_ranges(
    block: _MarkdownBlock, text: str, ranges: list[tuple[int, int]]
) -> _TextPiece:
    start, end = ranges[0][0], ranges[-1][1]
    return _TextPiece(block.section_path, text[start:end], block.start + start, block.start + end)


def _needs_split(text: str, token_limit: int) -> bool:
    return token_count(text) > token_limit or any(
        len(match.group()) > MAX_UNBROKEN_TOKEN_CHARS
        for match in TOKEN_PATTERN.finditer(text)
    )


def _tail_piece(piece: _TextPiece, count: int) -> _TextPiece | None:
    if count <= 0 or not piece.text:
        return None
    tokens = list(TOKEN_PATTERN.finditer(piece.text))
    if tokens and _token_cost(tokens[-1].group()) > count:
        offset = max(tokens[-1].start(), tokens[-1].end() - count * 4)
        return _TextPiece(piece.section_path, piece.text[offset:], piece.start + offset, piece.end)
    total = 0
    start_index = len(tokens)
    for index in range(len(tokens) - 1, -1, -1):
        total += _token_cost(tokens[index].group())
        start_index = index
        if total >= count:
            break
    if total < count:
        return piece
    offset = tokens[start_index].start()
    return _TextPiece(piece.section_path, piece.text[offset:], piece.start + offset, piece.end)


def _embedding_text(
    title: str, section_paths: list[str], content: str, token_limit: int
) -> str:
    prefix = "\n".join(dict.fromkeys([title, *section_paths]))
    available = max(1, token_limit - token_count(prefix) - 1)
    content_text = _truncate_tokens(content, available)
    return f"{prefix}\n{content_text}" if prefix else content_text


def _truncate_tokens(text: str, limit: int) -> str:
    total = 0
    for match in TOKEN_PATTERN.finditer(text):
        cost = _token_cost(match.group())
        if total + cost > limit:
            return text[: match.start()]
        total += cost
    return text


def _document_title(body: str, fallback: str) -> str:
    for line in body.splitlines():
        match = HEADING_PATTERN.match(line)
        if match:
            return match.group(2).strip()
    return fallback.replace("-", " ")


def _optional_text(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None
