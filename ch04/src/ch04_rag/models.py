from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


@dataclass(frozen=True)
class KnowledgeDocument:
    document_id: str
    title: str
    body: str
    source_uri: str
    source_version: str
    product_type: str | None
    tags: list[str] = field(default_factory=list)
    # Offset of ``body`` in the original Markdown file, including Front Matter.
    body_offset: int = 0


@dataclass(frozen=True)
class ChunkFragment:
    section_path: str
    content_span: tuple[int, int]
    source_span: tuple[int, int]


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    document_id: str
    chunk_no: int
    title: str
    content: str
    source_uri: str
    source_version: str
    product_type: str | None
    tags: list[str]
    fragments: list[ChunkFragment] = field(default_factory=list)
    embedding_text: str | None = None


@dataclass(frozen=True)
class SearchHit:
    chunk_id: str
    title: str
    content: str
    source_uri: str
    source_version: str
    product_type: str | None
    score: float
    rrf_score: float
    rerank_score: float | None
    retrieval_mode: str
    fragments: list[ChunkFragment] = field(default_factory=list)
    # 扩展后的上下文（含前后兄弟 chunk），为空时生成层回退 content
    expanded_context: str = ""


@dataclass(frozen=True)
class ConversationTurn:
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=128)
    product_type: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message must not be blank")
        return normalized


class Citation(BaseModel):
    chunk_id: str
    title: str
    source_uri: str
    source_version: str
    fragments: list[ChunkFragment] = Field(default_factory=list)


class RetrievalView(BaseModel):
    mode: str
    original_query: str
    search_query: str
    result_count: int
    degraded_reason: str | None = None


class ChatResponse(BaseModel):
    conversation_id: str
    answer: str
    citations: list[Citation]
    retrieval: RetrievalView


class HealthResponse(BaseModel):
    elasticsearch: Literal["ready", "unavailable"]
    llm: Literal["configured", "unconfigured"]
