from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .mysql_store import DatabaseUnavailable
from .service import ChatService

ROOT = Path(__file__).resolve().parent
# Service 在进程内复用：Demo 2 的内存 Session 才能跨请求保留数据。
app = FastAPI(title="Agent 短期记忆 Demo")
service = ChatService()


class ChatRequest(BaseModel):
    demo: str = Field(pattern=r"^demo[1-4]$")
    user_id: str = "customer-1001"
    session_id: str = "shipping-01"
    message: str = ""


@app.get("/")
async def index():
    # 页面和 API 共用一个 FastAPI 进程，启动后直接打开根路径即可。
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
async def health():
    # 缺少 Qwen Key 时应用会在导入配置时直接失败，能进入此路由即表示配置完整。
    return {"ok": True}


@app.post("/api/chat")
async def chat(request: ChatRequest):
    if not request.message:
        raise HTTPException(status_code=400, detail="message is required")
    try:
        return await service.chat(
            demo=request.demo,
            user_id=request.user_id,
            session_id=request.session_id,
            message=request.message,
        )
    except DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
