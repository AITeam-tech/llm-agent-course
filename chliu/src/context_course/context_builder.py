from __future__ import annotations

import json
import re
from typing import Dict, Iterable, List, Sequence

from .models import ContextConflict, Message, TaskState, ToolResult


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


class ContextBuilder:
    """构建可检查的模型上下文，不推断订单或其他业务事实。"""

    def __init__(self, history_limit: int = 8) -> None:
        self.history_limit = history_limit

    def build(
        self,
        current_text: str,
        state: TaskState,
        history: Iterable[Message],
        tool_results: Iterable[ToolResult],
        turn: int,
        system_rules: str = "",
        conflicts: Sequence[ContextConflict] = (),
    ) -> Dict[str, object]:
        selected_history, excluded = self._select_history(list(history))
        selected_tools, excluded_tools = self._select_tools(list(tool_results), turn)
        task_state = self._task_state(state)
        return {
            "system_rules": system_rules,
            "current_text": current_text,
            "task_state": task_state,
            "session_summary": self._session_summary(task_state, selected_tools, conflicts),
            "key_history": [message.__dict__ for message in selected_history],
            "tool_results": [result.__dict__ for result in selected_tools],
            "conflicts": [conflict.__dict__ for conflict in conflicts],
            "excluded": excluded + excluded_tools,
        }

    def to_model_messages(self, context: Dict[str, object]) -> List[Dict[str, str]]:
        verified_context = {
            "task_state": context["task_state"],
            "session_summary": context["session_summary"],
            "tool_results": context["tool_results"],
            "conflicts": context["conflicts"],
        }
        system_rules = str(context.get("system_rules") or "")
        system_content = system_rules + "\n\n" if system_rules else ""
        system_content += "已验证上下文：" + json.dumps(verified_context, ensure_ascii=False)
        messages = [{"role": "system", "content": system_content}]
        messages.extend(
            {"role": item["role"], "content": item["content"]}
            for item in context["key_history"]
        )
        messages.append({"role": "user", "content": str(context["current_text"])})
        return messages

    @staticmethod
    def raw_messages(
        history: Iterable[Message], current_text: str, system_rules: str = ""
    ) -> List[Dict[str, str]]:
        """保留宿主原始顺序，用作与上下文处理结果的可检查对照。"""
        messages: List[Dict[str, str]] = []
        if system_rules:
            messages.append({"role": "system", "content": system_rules})
        messages.extend({"role": item.role, "content": item.content} for item in history)
        messages.append({"role": "user", "content": current_text})
        return messages

    def _select_history(self, history: List[Message]) -> tuple[List[Message], List[str]]:
        selected: List[Message] = []
        excluded: List[str] = []
        seen = set()
        for message in reversed(history):
            if message.is_explicitly_irrelevant():
                excluded.append("宿主标注无关历史")
                continue
            # 角色不同的相同文字可能仍有语义，例如用户提问与客服复述，不能误删。
            normalized = (message.role, _normalize(message.content))
            if normalized in seen:
                excluded.append("重复历史")
                continue
            seen.add(normalized)
            if len(selected) == self.history_limit:
                excluded.append("超出关键历史窗口")
                continue
            selected.append(message)
        selected.reverse()
        return selected, excluded

    @staticmethod
    def _select_tools(results: List[ToolResult], turn: int) -> tuple[List[ToolResult], List[str]]:
        latest_by_tool: Dict[tuple[str, str], ToolResult] = {}
        excluded: List[str] = []
        for result in results:
            if result.is_explicitly_irrelevant():
                excluded.append("宿主标注无关工具结果")
                continue
            if not result.is_current_at(turn):
                excluded.append("过期工具结果")
                continue
            key = (result.tool_name, result.resource_id)
            previous = latest_by_tool.get(key)
            if previous is None or result.obtained_turn > previous.obtained_turn:
                if previous is not None:
                    excluded.append("同一工具同一资源的旧结果")
                latest_by_tool[key] = result
            else:
                excluded.append("同一工具同一资源的旧结果")
        return sorted(latest_by_tool.values(), key=lambda item: item.obtained_turn), excluded

    @staticmethod
    def _task_state(state: TaskState) -> Dict[str, object]:
        return {
            "task": state.task,
            "status": state.status,
            "confirmed_resource_id": state.confirmed_resource_id,
            "missing_fields": state.missing_fields,
            "confirmed_facts": state.confirmed_facts,
            "candidate_resource_id": state.candidate_resource_id,
            "candidate_turn": state.candidate_turn,
            "focus_resource_id": state.focus_resource_id,
            "focus_turn": state.focus_turn,
            "pending_action": state.pending_action,
            "pending_action_resource_id": state.pending_action_resource_id,
            "pending_action_allowed": state.can_execute_pending_action(),
            "last_updated_turn": state.last_updated_turn,
        }

    @staticmethod
    def _session_summary(
        task_state: Dict[str, object], tools: Sequence[ToolResult], conflicts: Sequence[ContextConflict]
    ) -> Dict[str, object]:
        """用可信结构化状态生成摘要，避免再让模型生成不可验证摘要。"""
        return {
            "active_task": task_state["task"],
            "task_status": task_state["status"],
            "confirmed_resource_id": task_state["confirmed_resource_id"],
            "focus_resource_id": task_state["focus_resource_id"],
            "missing_fields": task_state["missing_fields"],
            "pending_action": task_state["pending_action"],
            "pending_action_allowed": task_state["pending_action_allowed"],
            "available_tools": [item.tool_name for item in tools],
            "needs_review": bool(conflicts),
        }
