from __future__ import annotations

from typing import Any

from ..core import Message
from ..llm import QwenClient


def chat_without_memory(llm: QwenClient, message: str) -> dict[str, Any]:
    """只把当前输入交给模型，不读取也不保存历史消息。"""
    messages: list[Message] = [{"role": "user", "content": message}]
    return {"answer": llm.reply(messages), "messages": messages}
