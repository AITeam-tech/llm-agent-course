from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

MemoryStatus = Literal["written", "no_change", "read_degraded", "write_degraded"]


@dataclass(frozen=True)
class MemoryCandidate:
    memory_key: str
    text: str = ""
    action: Literal["UPSERT", "DELETE"] = "UPSERT"
    expires_at: datetime | None = None
    liked_items: tuple[str, ...] = ()
    disliked_items: tuple[str, ...] = ()


@dataclass(frozen=True)
class MemoryRecord:
    id: str
    text: str
    memory_key: str
    score: float | None = None
    created_at: str | None = None
    updated_at: str | None = None
    expires_at: str | None = None
    observed_at: str | None = None
    source_thread_id: str | None = None
    liked_items: tuple[str, ...] = ()
    disliked_items: tuple[str, ...] = ()


@dataclass(frozen=True)
class MemoryMutation:
    id: str
    memory_key: str
    event: Literal["ADD", "UPDATE", "DELETE", "NOOP"]


class ChatRequest(BaseModel):
    user_id: str = Field(default="customer-1001", min_length=1, max_length=128)
    thread_id: str = Field(default="session-a", min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)


class MemoryView(BaseModel):
    id: str
    text: str
    memory_key: str
    score: float | None = None
    created_at: str | None = None
    updated_at: str | None = None
    expires_at: str | None = None
    observed_at: str | None = None
    source_thread_id: str | None = None

    @classmethod
    def from_record(cls, record: MemoryRecord) -> MemoryView:
        return cls(**record.__dict__)


class MemoryMutationView(BaseModel):
    id: str
    memory_key: str
    event: str


class ChatResponse(BaseModel):
    thread_id: str
    answer: str
    recalled_memories: list[MemoryView]
    memory_status: MemoryStatus
    memory_events: list[MemoryMutationView]


class ChatMessageView(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatHistoryResponse(BaseModel):
    thread_id: str
    messages: list[ChatMessageView]


class MemoryListResponse(BaseModel):
    memories: list[MemoryView]


class DeleteMemoryResponse(BaseModel):
    deleted: bool
    memory_id: str
