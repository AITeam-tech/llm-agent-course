from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..llm import QwenClient
from .flow import InMemoryCheckpointChat


ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Demo 02 | 能接上话的客服")
# 图和 Checkpointer 在进程内只创建一次，后续 HTTP 请求才能恢复上一轮状态。
conversation = InMemoryCheckpointChat(QwenClient())


class ChatRequest(BaseModel):
    user_id: str = "customer-1001"
    session_id: str = "shipping-01"
    message: str = ""


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
async def health():
    return {"ok": True, "demo": "demo02"}


@app.post("/api/chat")
async def chat(request: ChatRequest):
    message = request.message.strip()
    user_id = request.user_id.strip()
    session_id = request.session_id.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    if not user_id or not session_id:
        raise HTTPException(status_code=400, detail="user_id and session_id are required")
    return conversation.chat(
        user_id=user_id,
        session_id=session_id,
        message=message,
    )


@app.get("/api/history")
async def history(
    user_id: str = Query(default="customer-1001"),
    session_id: str = Query(default="shipping-01"),
):
    user_id = user_id.strip()
    session_id = session_id.strip()
    if not user_id or not session_id:
        raise HTTPException(status_code=400, detail="user_id and session_id are required")
    return conversation.history(user_id=user_id, session_id=session_id)
