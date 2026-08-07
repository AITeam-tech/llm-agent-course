from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
from typing import Iterable

import yaml

from .models import KnowledgeChunk, KnowledgeDocument


TOKEN_PATTERN = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\s]")
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def load_markdown_documents(paths: Iterable[Path]) -> list[KnowledgeDocument]:
    documents: list[KnowledgeDocument] = []
    for path in sorted(paths):
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        metadata, body = _split_front_matter(raw)
        document_id = sha256(path.resolve().as_posix().encode("utf-8")).hexdigest()[:20]
        documents.append(
            KnowledgeDocument(
                document_id=document_id,
                title=_document_title(body, path.stem),
                body=body,
                source_uri=path.resolve().as_posix(),
                product_type=_optional_text(metadata.get("product_type")),
                tags=[str(item) for item in metadata.get("tags", []) if str(item).strip()],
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
    document: KnowledgeDocument, *, token_limit: int = 420, overlap_tokens: int = 48
) -> list[KnowledgeChunk]:
    chunks: list[KnowledgeChunk] = []
    blocks = _markdown_blocks(document.body)
    content_blocks: list[str] = []
    current_section = ""
    current_tokens = 0

    def flush() -> None:
        nonlocal content_blocks, current_tokens
        content = "\n\n".join(content_blocks).strip()
        if not content:
            return
        chunks.append(
            KnowledgeChunk(
                chunk_id=f"{document.document_id}:{len(chunks) + 1}",
                document_id=document.document_id,
                chunk_no=len(chunks) + 1,
                title=document.title,
                content=content,
                source_uri=document.source_uri,
                section_path=current_section,
                product_type=document.product_type,
                tags=document.tags,
            )
        )
        overlap = _tail_tokens(content, overlap_tokens)
        content_blocks = [overlap] if overlap else []
        current_tokens = token_count(overlap)

    for section_path, block in blocks:
        pieces = _split_long_block(block, token_limit)
        for piece in pieces:
            piece_tokens = token_count(piece)
            if content_blocks and current_tokens + piece_tokens > token_limit:
                flush()
            current_section = section_path or current_section
            content_blocks.append(piece)
            current_tokens += piece_tokens
    flush()
    return chunks


def token_count(text: str) -> int:
    return len(TOKEN_PATTERN.findall(text))


def _split_front_matter(raw: str) -> tuple[dict[str, object], str]:
    if not raw.startswith("---\n"):
        return {}, raw
    closing = raw.find("\n---\n", 4)
    if closing < 0:
        return {}, raw
    metadata = yaml.safe_load(raw[4:closing]) or {}
    if not isinstance(metadata, dict):
        raise ValueError("Markdown front matter must be a mapping")
    return metadata, raw[closing + 5 :].strip()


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
        heading = HEADING_PATTERN.match(line)
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            paragraph.append(line)
        elif heading and not in_code_block:
            flush_paragraph()
            level = len(heading.group(1))
            headings = headings[: level - 1]
            headings.append(heading.group(2).strip())
        elif not line.strip() and not in_code_block:
            flush_paragraph()
        else:
            paragraph.append(line)
    flush_paragraph()
    return blocks or [("", body)]


def _split_long_block(text: str, token_limit: int) -> list[str]:
    if token_count(text) <= token_limit:
        return [text]
    pieces: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for sentence in re.split(r"(?<=[。！？.!?])\s*", text):
        if not sentence:
            continue
        sentence_tokens = token_count(sentence)
        if current and current_tokens + sentence_tokens > token_limit:
            pieces.append(" ".join(current))
            current, current_tokens = [], 0
        current.append(sentence)
        current_tokens += sentence_tokens
    if current:
        pieces.append(" ".join(current))
    return pieces


def _tail_tokens(text: str, count: int) -> str:
    if count <= 0:
        return ""
    tokens = TOKEN_PATTERN.findall(text)
    return "".join(tokens[-count:]) if len(tokens) > count else text


def _document_title(body: str, fallback: str) -> str:
    for line in body.splitlines():
        match = HEADING_PATTERN.match(line)
        if match:
            return match.group(2).strip()
    return fallback.replace("-", " ")


def _optional_text(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None
