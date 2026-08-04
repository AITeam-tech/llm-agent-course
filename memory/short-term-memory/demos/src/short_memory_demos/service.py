from __future__ import annotations

from typing import Any

from .compression import compress_messages
from .config import settings
from .core import Message
from .langgraph_flow import run_checkpoint_conversation
from .llm import QwenClient
from .memory_flow import MemoryConversation, run_stateless_conversation
from .mysql_store import MySQLStore


class ChatService:
    def __init__(self) -> None:
        self.mysql_store = MySQLStore(settings.mysql_url)
        self.llm = QwenClient()
        # Demo 02 的图和 InMemorySaver 必须跨 HTTP 请求复用，才能恢复上一轮状态。
        self.memory_conversation = MemoryConversation(self.llm)

    async def chat(
        self,
        *,
        demo: str,
        user_id: str,
        session_id: str,
        message: str,
    ) -> dict[str, Any]:
        if demo == "demo1":
            return run_stateless_conversation(self.llm, message)
        if demo == "demo2":
            return self.memory_conversation.chat(
                user_id=user_id,
                session_id=session_id,
                message=message,
            )
        elif demo == "demo3":
            messages = await self._mysql_messages(user_id, session_id, message)
        elif demo == "demo4":
            return run_checkpoint_conversation(
                self.llm,
                settings.mysql_url,
                user_id=user_id,
                session_id=session_id,
                message=message,
            )
        else:
            raise ValueError(f"Unknown demo: {demo}")

        answer = self.llm.reply(messages)
        if demo == "demo3":
            self.mysql_store.append(user_id, session_id, {"role": "assistant", "content": answer})
        return {"answer": answer, "messages": messages}

    async def _mysql_messages(self, user_id: str, session_id: str, message: str) -> list[Message]:
        self.mysql_store.initialize()
        messages = [
            *self.mysql_store.load_session(user_id, session_id).messages,
            {"role": "user", "content": message},
        ]
        messages = compress_messages(self.llm, messages)
        self.mysql_store.replace(user_id, session_id, messages)
        return messages
