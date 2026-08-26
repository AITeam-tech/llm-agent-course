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
        system_rules: str = "",
        conflicts: Iterable = (),
    ) -> Dict[str, object]:
        context = self.builder.build(
            current_text, state, history, tool_results, turn, system_rules, tuple(conflicts)
        )
        history_before_window = context["key_history"]
        context["key_history"] = history_before_window[-self.recent_window :]
        removed = len(history_before_window) - len(context["key_history"])
        if removed:
            context["excluded"] = [*context["excluded"], *["超出最近消息窗口"] * removed]
        return context

    def prune_messages(
        self,
        current_text: str,
        state: TaskState,
        history: Iterable[Message],
        tool_results: Iterable[ToolResult],
        turn: int,
        system_rules: str = "",
        conflicts: Iterable = (),
    ) -> tuple[list[dict[str, str]], Dict[str, object]]:
        """返回裁剪后的实际模型消息及其快照，便于回放和 AB 检查。"""
        context = self.prune(
            current_text, state, history, tool_results, turn, system_rules, conflicts
        )
        return self.builder.to_model_messages(context), context
