"""FastAPI 入口：管理服务生命周期，并暴露聊天和记忆 CRUD API。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Error as PostgresError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .config import Settings
from .graph import LongTermMemoryChat
from .llm import QwenAgentModel
from .memory import (
    Mem0MemoryStore,
    MemoryBackend,
    MemoryNotFoundError,
    MemoryOwnershipError,
    MemoryUnavailableError,
)
from .models import (
    ChatRequest,
    ChatResponse,
    ChatHistoryResponse,
    ChatMessageView,
    DeleteMemoryResponse,
    MemoryListResponse,
    MemoryMutationView,
    MemoryView,
)
from .tools import TeachingOrderTool

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class AppServices:
    conversation: LongTermMemoryChat
    memory: MemoryBackend


@contextmanager
def open_services() -> Iterator[AppServices]:
    """按应用生命周期创建并释放真实外部依赖。"""

    settings = Settings.from_env()
    memory = Mem0MemoryStore(settings)
    model = QwenAgentModel(settings)
    # 连接池会在借出连接前执行健康检查，并丢弃网络中断后的坏连接。直接持有单个
    # 长连接时，一次断线会让后续所有 checkpoint 请求持续失败，直到服务重启。
    with ConnectionPool(
        settings.postgres_connection_string,
        min_size=1,
        max_size=4,
        check=ConnectionPool.check_connection,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    ) as pool:
        checkpointer = PostgresSaver(pool)
        checkpointer.setup()
        yield AppServices(
            conversation=LongTermMemoryChat(
                model=model,
                memory=memory,
                checkpointer=checkpointer,
                order_tool=TeachingOrderTool(),
            ),
            memory=memory,
        )


def create_app(
    service_factory: Callable[[], Iterator[AppServices]] | None = None,
) -> FastAPI:
    factory = service_factory or open_services

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # 所有请求共享同一组服务对象。测试通过 service_factory 注入 Fake，
        # 因而无需连接真实 Qwen、PostgreSQL 或 Elasticsearch。
        with factory() as services:
            app.state.services = services
            yield

    application = FastAPI(
        title="电商客服长期记忆 Demo",
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.get("/")
    async def index():
        return FileResponse(ROOT / "static" / "index.html")

    @application.get("/api/health")
    def health(request: Request):
        services = _services(request)
        try:
            elasticsearch = services.memory.health()
        except MemoryUnavailableError:
            return {
                "ok": False,
                "short_term": "postgresql",
                "long_term": "unavailable",
            }
        return {
            "ok": True,
            "short_term": "postgresql",
            "long_term": "elasticsearch",
            "elasticsearch_version": elasticsearch["version"],
        }

    @application.post("/api/chat", response_model=ChatResponse)
    def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        user_id = payload.user_id.strip()
        thread_id = payload.thread_id.strip()
        message = payload.message.strip()
        if not user_id or not thread_id or not message:
            raise HTTPException(
                status_code=400,
                detail="user_id, thread_id and message are required",
            )
        try:
            result = _services(request).conversation.chat(
                user_id=user_id,
                thread_id=thread_id,
                message=message,
            )
        except (PostgresError, PoolTimeout) as exc:
            raise _short_term_unavailable() from exc
        return ChatResponse(
            thread_id=thread_id,
            answer=result["answer"],
            recalled_memories=[
                MemoryView.from_record(item) for item in result["recalled_memories"]
            ],
            memory_status=result["memory_status"],
            memory_events=[
                MemoryMutationView(**item.__dict__) for item in result["memory_events"]
            ],
        )

    @application.get("/api/history", response_model=ChatHistoryResponse)
    def chat_history(
        request: Request,
        user_id: str = Query(min_length=1, max_length=128),
        thread_id: str = Query(min_length=1, max_length=128),
    ) -> ChatHistoryResponse:
        normalized_user_id = user_id.strip()
        normalized_thread_id = thread_id.strip()
        try:
            messages = _services(request).conversation.history(
                user_id=normalized_user_id,
                thread_id=normalized_thread_id,
            )
        except (PostgresError, PoolTimeout) as exc:
            raise _short_term_unavailable() from exc
        return ChatHistoryResponse(
            thread_id=normalized_thread_id,
            messages=[ChatMessageView(**item) for item in messages],
        )

    @application.get("/api/memories", response_model=MemoryListResponse)
    def list_memories(
        request: Request,
        user_id: str = Query(min_length=1, max_length=128),
        memory_key: str | None = Query(default=None, max_length=128),
    ) -> MemoryListResponse:
        try:
            records = _services(request).memory.list(
                user_id=user_id.strip(),
                memory_key=memory_key.strip() if memory_key else None,
            )
        except MemoryUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return MemoryListResponse(
            memories=[MemoryView.from_record(item) for item in records]
        )

    @application.delete(
        "/api/memories/{memory_id}", response_model=DeleteMemoryResponse
    )
    def delete_memory(
        memory_id: str,
        request: Request,
        user_id: str = Query(min_length=1, max_length=128),
    ) -> DeleteMemoryResponse:
        try:
            _services(request).memory.delete(
                user_id=user_id.strip(), memory_id=memory_id
            )
        except MemoryNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MemoryOwnershipError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except MemoryUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return DeleteMemoryResponse(deleted=True, memory_id=memory_id)

    return application


def _services(request: Request) -> AppServices:
    return request.app.state.services


def _short_term_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="短期会话存储暂时不可用，请稍后重试",
    )


app = create_app()
