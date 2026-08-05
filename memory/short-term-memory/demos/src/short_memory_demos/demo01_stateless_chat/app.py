from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..llm import QwenClient
from .flow import chat_without_memory


ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Demo 01 | 没有记忆的客服")
llm = QwenClient()


class ChatRequest(BaseModel):
    message: str = ""


@app.get("/")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
async def health():
    return {"ok": True, "demo": "demo01"}


@app.post("/api/chat")
async def chat(request: ChatRequest):
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    return chat_without_memory(llm, message)
