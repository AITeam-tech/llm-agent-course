from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..llm import QwenClient
from .flow import ContextCompressionChat


ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Demo 04 | 对话很长也不用全部发送")
conversation = ContextCompressionChat(QwenClient())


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
    return {"ok": True, "demo": "demo04"}


@app.post("/api/seed")
async def seed(request: SessionRequest):
    user_id, session_id = _validated_session(request)
    return conversation.seed(user_id=user_id, session_id=session_id)


@app.post("/api/reset")
async def reset(request: SessionRequest):
    user_id, session_id = _validated_session(request)
    return conversation.reset(user_id=user_id, session_id=session_id)


@app.post("/api/chat")
async def chat(request: ChatRequest):
    user_id, session_id = _validated_session(request)
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    return conversation.chat(
        user_id=user_id,
        session_id=session_id,
        message=message,
    )
