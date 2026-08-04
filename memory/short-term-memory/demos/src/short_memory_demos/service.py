from __future__ import annotations

from typing import Any

from .compression import compress_messages
from .config import settings
from .core import MemorySessionStore, Message
from .langgraph_flow import run_checkpoint_conversation
from .llm import QwenClient
from .mysql_store import MySQLStore


class ChatService:
    def __init__(self) -> None:
        self.memory_store = MemorySessionStore()
        self.mysql_store = MySQLStore(settings.mysql_url)
        self.llm = QwenClient()

    async def chat(
        self,
        *,
        demo: str,
        user_id: str,
        session_id: str,
        message: str,
    ) -> dict[str, Any]:
        if demo == "demo1":
            messages: list[Message] = [{"role": "user", "content": message}]
        elif demo == "demo2":
            messages = await self._memory_messages(user_id, session_id, message)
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
        if demo == "demo2":
            self.memory_store.append(user_id, session_id, [{"role": "assistant", "content": answer}])
        elif demo == "demo3":
            self.mysql_store.append(user_id, session_id, {"role": "assistant", "content": answer})
        return {"answer": answer, "messages": messages}

    async def _memory_messages(self, user_id: str, session_id: str, message: str) -> list[Message]:
        session = self.memory_store.get(user_id, session_id)
        messages = [*session.messages, {"role": "user", "content": message}]
        messages = compress_messages(self.llm, messages)
        self.memory_store.replace(user_id, session_id, messages)
        return messages

    async def _mysql_messages(self, user_id: str, session_id: str, message: str) -> list[Message]:
        self.mysql_store.initialize()
        messages = [
            *self.mysql_store.load_session(user_id, session_id).messages,
            {"role": "user", "content": message},
        ]
        messages = compress_messages(self.llm, messages)
        self.mysql_store.replace(user_id, session_id, messages)
        return messages
