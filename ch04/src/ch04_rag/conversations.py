from __future__ import annotations

from collections import defaultdict
from threading import RLock
from uuid import uuid4

from .models import ConversationTurn


class InMemoryConversationStore:
    def __init__(self, *, max_turns: int):
        self.max_turns = max_turns
        self._turns: dict[str, list[ConversationTurn]] = defaultdict(list)
        self._lock = RLock()

    def get_or_create(self, conversation_id: str | None) -> str:
        with self._lock:
            identifier = conversation_id or f"conv-{uuid4().hex}"
            self._turns.setdefault(identifier, [])
            return identifier

    def history(self, conversation_id: str) -> list[ConversationTurn]:
        with self._lock:
            return list(self._turns.get(conversation_id, [])[-self.max_turns :])

    def append(self, conversation_id: str, turn: ConversationTurn) -> None:
        with self._lock:
            entries = self._turns[conversation_id]
            entries.append(turn)
            del entries[:-self.max_turns]
