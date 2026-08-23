from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from .context_builder import ContextBuilder
from .models import ContextConflict, Message, TaskState, ToolResult


class ConversationContext:
    """单连接上下文，确认订单和工具结果只能由宿主可信代码写入。"""

    def __init__(self, history_limit: int = 8, system_rules: str = "") -> None:
        self._builder = ContextBuilder(history_limit=history_limit)
        self._system_rules = system_rules
        self._state = TaskState()
        self._tool_results: List[ToolResult] = []
        self._conflicts: List[ContextConflict] = []

    def update_task(
        self, task: str, status: str, confirmed_facts: Dict[str, str], turn: Optional[int] = None
    ) -> None:
        self._state.update(task, status, confirmed_facts, turn)

    def register_order_candidate(self, resource_id: str, turn: int) -> None:
        """记录待验证候选订单；候选值不等于已确认订单。"""
        conflict = self._state.register_candidate(resource_id, turn)
        if conflict is not None:
            self._conflicts.append(conflict)

    def confirm_order(
        self, resource_id: str, status: str, confirmed_facts: Dict[str, str], turn: int
    ) -> None:
        """仅在订单工具完成权限和归属校验后调用。"""
        self._state.confirm_resource(resource_id, status, confirmed_facts, turn)
        self._conflicts = [item for item in self._conflicts if item.field != "resource_id"]

    def record_tool_result(self, result: ToolResult) -> None:
        self._tool_results.append(result)

    def build_messages(
        self, history: Iterable[Dict[str, str]], current_text: str, turn: int
    ) -> Tuple[List[Dict[str, str]], Dict[str, object]]:
        messages = [
            Message(
                item["role"],
                item["content"],
                index,
                item.get("context_relevance"),
            )
            for index, item in enumerate(history, start=1)
        ]
        context = self._builder.build(
            current_text,
            self._state,
            messages,
            self._tool_results,
            turn,
            system_rules=self._system_rules,
            conflicts=self._conflicts,
        )
        return self._builder.to_model_messages(context), context

    def clear(self) -> None:
        self._state = TaskState()
        self._tool_results.clear()
        self._conflicts.clear()
