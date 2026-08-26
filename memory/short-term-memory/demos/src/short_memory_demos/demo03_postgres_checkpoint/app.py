from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import load_postgres_settings
from ..llm import QwenClient
from .flow import PostgresCheckpointChat, open_postgres_checkpoint_chat


ROOT = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    postgres = load_postgres_settings()
    with open_postgres_checkpoint_chat(
        QwenClient(), postgres.connection_string
    ) as conversation:
        app.state.conversation = conversation
        yield


app = FastAPI(title="Demo 03 | 重启后还能接上话的客服", lifespan=lifespan)


class ChatRequest(BaseModel):
    user_id: str = "customer-1001"
    session_id: str = "shipping-01"
    message: str = ""


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
async def health():
    return {"ok": True, "demo": "demo03", "storage": "postgresql"}


@app.post("/api/chat")
def chat(payload: ChatRequest, request: Request):
    message = payload.message.strip()
    user_id = payload.user_id.strip()
    session_id = payload.session_id.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    if not user_id or not session_id:
        raise HTTPException(status_code=400, detail="user_id and session_id are required")

    conversation: PostgresCheckpointChat = request.app.state.conversation
    return conversation.chat(
        user_id=user_id,
        session_id=session_id,
        message=message,
    )


@app.get("/api/history")
def history(
    request: Request,
    user_id: str = Query(default="customer-1001"),
    session_id: str = Query(default="shipping-01"),
):
    user_id = user_id.strip()
    session_id = session_id.strip()
    if not user_id or not session_id:
        raise HTTPException(status_code=400, detail="user_id and session_id are required")
    conversation: PostgresCheckpointChat = request.app.state.conversation
    return conversation.history(user_id=user_id, session_id=session_id)
