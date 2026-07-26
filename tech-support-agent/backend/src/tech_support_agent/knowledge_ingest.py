from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
from typing import Any, Iterable


_TOKEN_PATTERN = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\s]")
_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def load_documents_from_paths(
    paths: Iterable[str],
    *,
    project_key: str,
) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for raw_path in paths:
        path = Path(raw_path).resolve()
        body = path.read_text(encoding="utf-8").strip()
        if not body:
            continue
        documents.append(
            {
                "document_id": _stable_document_id(path),
                "title": _document_title(body, fallback=path.stem),
                "body": body,
                "source": path.suffix.lstrip(".") or "text",
                "source_uri": path.as_posix(),
                "source_hash": sha256(body.encode("utf-8")).hexdigest(),
                "tags": [path.parent.name, "manual-import"],
                "project_key": project_key,
                "department_id": "tech-support",
            }
        )
    return documents


def chunk_document(
    document: dict[str, Any],
    *,
    token_limit: int,
    overlap_tokens: int,
) -> list[dict[str, Any]]:
    blocks = _markdown_blocks(str(document["body"]))
    chunks: list[dict[str, Any]] = []
    current_blocks: list[str] = []
    current_section = ""
    current_tokens = 0

    def flush() -> None:
        nonlocal current_blocks, current_tokens
        content = "\n\n".join(current_blocks).strip()
        if not content:
            return
        chunk_no = len(chunks) + 1
        source_hash = str(document.get("source_hash") or "")
        chunks.append(
            {
                "chunk_id": f"{document['document_id']}::{source_hash[:16]}::{chunk_no}",
                "chunk_no": chunk_no,
                "section_path": current_section,
                "content": content,
            }
        )
        overlap = _tail_tokens(content, overlap_tokens)
        current_blocks = [overlap] if overlap else []
        current_tokens = _token_count(overlap)

    for section_path, block in blocks:
        block_tokens = _token_count(block)
        if current_blocks and current_tokens + block_tokens > token_limit:
            flush()
        if block_tokens > token_limit:
            for part in _split_long_block(block, token_limit):
                if current_blocks and current_tokens + _token_count(part) > token_limit:
                    flush()
                current_section = section_path or current_section
                current_blocks.append(part)
                current_tokens += _token_count(part)
                flush()
            continue
        current_section = section_path or current_section
        current_blocks.append(block)
        current_tokens += block_tokens
    flush()
    return chunks


def _markdown_blocks(body: str) -> list[tuple[str, str]]:
    headings: list[str] = []
    blocks: list[tuple[str, str]] = []
    paragraph: list[str] = []
    in_code_block = False

    def flush_paragraph() -> None:
        nonlocal paragraph
        text = "\n".join(paragraph).strip()
        if text:
            blocks.append((" > ".join(headings), text))
        paragraph = []

    for line in body.splitlines():
        heading = _HEADING_PATTERN.match(line)
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            paragraph.append(line)
            continue
        if heading and not in_code_block:
            flush_paragraph()
            level = len(heading.group(1))
            headings = headings[: level - 1]
            headings.append(heading.group(2).strip())
            continue
        if not line.strip() and not in_code_block:
            flush_paragraph()
            continue
        paragraph.append(line)
    flush_paragraph()
    return blocks or [("", body)]


def _split_long_block(text: str, token_limit: int) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for sentence in re.split(r"(?<=[。！？.!?])\s*", text):
        if not sentence:
            continue
        sentence_tokens = _token_count(sentence)
        if current and current_tokens + sentence_tokens > token_limit:
            parts.append(" ".join(current))
            current = []
            current_tokens = 0
        current.append(sentence)
        current_tokens += sentence_tokens
    if current:
        parts.append(" ".join(current))
    return parts or [text]


def _tail_tokens(text: str, token_limit: int) -> str:
    if token_limit <= 0:
        return ""
    tokens = _TOKEN_PATTERN.findall(text)
    if len(tokens) <= token_limit:
        return text
    return "".join(tokens[-token_limit:])


def _token_count(text: str) -> int:
    return len(_TOKEN_PATTERN.findall(text))


def _document_title(body: str, *, fallback: str) -> str:
    for line in body.splitlines():
        heading = _HEADING_PATTERN.match(line)
        if heading:
            return heading.group(2).strip()
    return fallback.replace("_", " ")


def _stable_document_id(path: Path) -> str:
    digest = sha256(path.as_posix().encode("utf-8")).hexdigest()[:16]
    normalized_stem = re.sub(r"[^A-Za-z0-9_-]+", "-", path.stem).strip("-")
    return f"{normalized_stem[:80] or 'document'}-{digest}"
