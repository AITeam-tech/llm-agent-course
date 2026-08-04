from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from threading import RLock


Message = dict[str, str]


@dataclass
class SessionData:
    """会话只保存可供模型继续对话的消息，不保存业务任务状态。"""

    messages: list[Message] = field(default_factory=list)


class MemorySessionStore:
    """Demo 2 使用的进程内消息 Session。"""

    def __init__(self) -> None:
        self._sessions: dict[tuple[str, str], SessionData] = {}
        self._lock = RLock()

    def get(self, user_id: str, session_id: str) -> SessionData:
        with self._lock:
            return deepcopy(
                self._sessions.setdefault((user_id, session_id), SessionData())
            )

    def append(self, user_id: str, session_id: str, messages: list[Message]) -> None:
        with self._lock:
            session = self._sessions.setdefault((user_id, session_id), SessionData())
            session.messages.extend(deepcopy(messages))

    def replace(self, user_id: str, session_id: str, messages: list[Message]) -> None:
        with self._lock:
            self._sessions[(user_id, session_id)] = SessionData(deepcopy(messages))

    def clear(self, user_id: str, session_id: str) -> None:
        with self._lock:
            self._sessions.pop((user_id, session_id), None)
