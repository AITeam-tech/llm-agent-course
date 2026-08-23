from __future__ import annotations

from typing import Dict, Iterable

from .context_builder import ContextBuilder
from .models import Message, TaskState, ToolResult


class ContextPruner:
    def __init__(self, builder: ContextBuilder, recent_window: int = 4) -> None:
        self.builder = builder
        self.recent_window = recent_window

    def prune(
        self,
        current_text: str,
        state: TaskState,
        history: Iterable[Message],
        tool_results: Iterable[ToolResult],
        turn: int,
    ) -> Dict[str, object]:
        context = self.builder.build(current_text, state, history, tool_results, turn)
        context["key_history"] = context["key_history"][-self.recent_window :]
        return context
