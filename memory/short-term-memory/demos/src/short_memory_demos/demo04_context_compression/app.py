from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import load_postgres_settings
from ..llm import QwenClient
from .flow import ContextCompressionChat, open_postgres_context_compression_chat


ROOT = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 在应用启动时创建一次模型和 PostgreSQL checkpointer，所有请求复用同一会话服务。
    postgres = load_postgres_settings()
    qwen = QwenClient()
    with open_postgres_context_compression_chat(
        qwen.chat_model, postgres.connection_string
    ) as conversation:
        app.state.conversation = conversation
        yield


app = FastAPI(title="Demo 04 | 对话很长也不用全部发送", lifespan=lifespan)


class SessionRequest(BaseModel):
    user_id: str = "customer-1001"
    session_id: str = "shipping-01"


class ChatRequest(SessionRequest):
    message: str = ""


def _validated_session(request: SessionRequest) -> tuple[str, str]:
    # user_id 和 session_id 共同决定 checkpoint 的 thread_id，空值会破坏会话隔离。
    user_id = request.user_id.strip()
    session_id = request.session_id.strip()
    if not user_id or not session_id:
        raise HTTPException(status_code=400, detail="user_id and session_id are required")
    return user_id, session_id


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
async def health():
    return {"ok": True, "demo": "demo04", "storage": "postgresql"}


@app.post("/api/reset")
def reset(payload: SessionRequest, request: Request):
    user_id, session_id = _validated_session(payload)
    # lifespan 中创建的服务放在 app.state，路由不重复初始化数据库连接。
    conversation: ContextCompressionChat = request.app.state.conversation
    return conversation.reset(user_id=user_id, session_id=session_id)


@app.post("/api/chat")
def chat(payload: ChatRequest, request: Request):
    user_id, session_id = _validated_session(payload)
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    # flow 层负责恢复 checkpoint、运行摘要中间件、调用模型并保存新状态。
    conversation: ContextCompressionChat = request.app.state.conversation
    return conversation.chat(
        user_id=user_id,
        session_id=session_id,
        message=message,
    )


@app.get("/api/history")
def history(
    request: Request,
    user_id: str = "customer-1001",
    session_id: str = "shipping-01",
):
    user_id = user_id.strip()
    session_id = session_id.strip()
    if not user_id or not session_id:
        raise HTTPException(status_code=400, detail="user_id and session_id are required")
    conversation: ContextCompressionChat = request.app.state.conversation
    return conversation.history(user_id=user_id, session_id=session_id)
