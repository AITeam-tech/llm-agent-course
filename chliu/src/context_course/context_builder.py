from __future__ import annotations

import json
import re
from typing import Dict, Iterable, List

from .models import Message, TaskState, ToolResult


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


class ContextBuilder:
    """构建可检查的模型上下文，不推断任何业务事实。"""

    def __init__(self, history_limit: int = 8) -> None:
        self.history_limit = history_limit

    def build(
        self,
        current_text: str,
        state: TaskState,
        history: Iterable[Message],
        tool_results: Iterable[ToolResult],
        turn: int,
    ) -> Dict[str, object]:
        selected_history, excluded = self._select_history(list(history))
        selected_tools, excluded_tools = self._select_tools(list(tool_results), turn)
        return {
            "current_text": current_text,
            "task_state": {
                "task": state.task,
                "status": state.status,
                "confirmed_resource_id": state.confirmed_resource_id,
                "missing_fields": state.missing_fields,
                "confirmed_facts": state.confirmed_facts,
            },
            "key_history": [message.__dict__ for message in selected_history],
            "tool_results": [result.__dict__ for result in selected_tools],
            "excluded": excluded + excluded_tools,
        }

    def to_model_messages(self, context: Dict[str, object]) -> List[Dict[str, str]]:
        verified_context = {
            "task_state": context["task_state"],
            "tool_results": context["tool_results"],
        }
        messages = [
            {
                "role": "system",
                "content": "已验证上下文：" + json.dumps(verified_context, ensure_ascii=False),
            }
        ]
        messages.extend(
            {"role": item["role"], "content": item["content"]}
            for item in context["key_history"]
        )
        messages.append({"role": "user", "content": str(context["current_text"])})
        return messages

    def _select_history(self, history: List[Message]) -> tuple[List[Message], List[str]]:
        selected: List[Message] = []
        excluded: List[str] = []
        seen = set()
        for message in reversed(history):
            normalized = _normalize(message.content)
            if normalized in seen:
                excluded.append("重复历史")
                continue
            seen.add(normalized)
            selected.append(message)
            if len(selected) == self.history_limit:
                break
        selected.reverse()
        return selected, excluded

    @staticmethod
    def _select_tools(results: List[ToolResult], turn: int) -> tuple[List[ToolResult], List[str]]:
        latest_by_tool: Dict[str, ToolResult] = {}
        excluded: List[str] = []
        for result in results:
            if not result.is_current_at(turn):
                excluded.append("过期工具结果")
                continue
            previous = latest_by_tool.get(result.tool_name)
            if previous is None or result.obtained_turn > previous.obtained_turn:
                latest_by_tool[result.tool_name] = result
        return list(latest_by_tool.values()), excluded
