from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

from .context_builder import ContextBuilder
from .models import Message, TaskState, ToolResult


class ConversationContext:
    """单连接上下文，所有已确认任务事实均由宿主代码提供。"""

    def __init__(self, history_limit: int = 8) -> None:
        self._builder = ContextBuilder(history_limit=history_limit)
        self._state = TaskState()
        self._tool_results: List[ToolResult] = []

    def update_task(self, task: str, status: str, confirmed_facts: Dict[str, str]) -> None:
        self._state.update(task, status, confirmed_facts)

    def record_tool_result(self, result: ToolResult) -> None:
        self._tool_results.append(result)

    # history：当前 WebSocket 连接此前已经完成的用户/助手消息。
    # transcript：本轮 ASR 识别出的文本，或文本输入内容。
    # turn_number：当前是第几轮，用于判断工具结果是否过期。
    def build_messages(
        self, history: Iterable[Dict[str, str]], current_text: str, turn: int
    ) -> Tuple[List[Dict[str, str]], Dict[str, object]]:
        messages = [
            Message(item["role"], item["content"], index)
            for index, item in enumerate(history, start=1)
        ]
        context = self._builder.build(current_text, self._state, messages, self._tool_results, turn)
        return self._builder.to_model_messages(context), context

    def clear(self) -> None:
        self._state = TaskState()
        self._tool_results.clear()
