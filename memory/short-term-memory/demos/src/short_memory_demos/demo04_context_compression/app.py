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


@app.post("/api/seed")
def seed(payload: SessionRequest, request: Request):
    user_id, session_id = _validated_session(payload)
    conversation: ContextCompressionChat = request.app.state.conversation
    return conversation.seed(user_id=user_id, session_id=session_id)


@app.post("/api/reset")
def reset(payload: SessionRequest, request: Request):
    user_id, session_id = _validated_session(payload)
    conversation: ContextCompressionChat = request.app.state.conversation
    return conversation.reset(user_id=user_id, session_id=session_id)


@app.post("/api/chat")
def chat(payload: ChatRequest, request: Request):
    user_id, session_id = _validated_session(payload)
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    conversation: ContextCompressionChat = request.app.state.conversation
    return conversation.chat(
        user_id=user_id,
        session_id=session_id,
        message=message,
    )
