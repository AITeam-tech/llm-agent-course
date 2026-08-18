from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph

from .llm import AgentModel
from .memory import MemoryBackend, MemoryUnavailableError
from .models import MemoryMutation, MemoryRecord, MemoryStatus
from .tools import TeachingOrderTool

logger = logging.getLogger(__name__)


class LongTermMemoryState(MessagesState):
    user_id: str
    thread_id: str
    current_message: str
    recalled_memories: list[dict[str, Any]]
    business_result: str | None
    answer: str
    memory_status: MemoryStatus
    memory_events: list[dict[str, str]]


class LongTermMemoryChat:
    def __init__(
        self,
        *,
        model: AgentModel,
        memory: MemoryBackend,
        checkpointer: BaseCheckpointSaver[str],
        order_tool: TeachingOrderTool | None = None,
    ) -> None:
        self._model = model
        self._memory = memory
        self._order_tool = order_tool or TeachingOrderTool()
        self._invoke_lock = Lock()

        builder = StateGraph(LongTermMemoryState)
        builder.add_node("recall_memory", self._recall_memory)
        builder.add_node("query_business", self._query_business)
        builder.add_node("generate_answer", self._generate_answer)
        builder.add_node("write_memory", self._write_memory)
        builder.add_edge(START, "recall_memory")
        builder.add_edge("recall_memory", "query_business")
        builder.add_edge("query_business", "generate_answer")
        builder.add_edge("generate_answer", "write_memory")
        builder.add_edge("write_memory", END)
        self.graph = builder.compile(checkpointer=checkpointer)

    def chat(
        self,
        *,
        user_id: str,
        thread_id: str,
        message: str,
    ) -> dict[str, Any]:
        config = {"configurable": {"thread_id": f"{user_id}:{thread_id}"}}
        with self._invoke_lock:
            result = self.graph.invoke(
                {
                    "messages": [{"role": "user", "content": message}],
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "current_message": message,
                    "recalled_memories": [],
                    "business_result": None,
                    "memory_status": "no_change",
                    "memory_events": [],
                },
                config=config,
            )
        return {
            "thread_id": thread_id,
            "answer": result["answer"],
            "recalled_memories": [
                MemoryRecord(**item) for item in result.get("recalled_memories", [])
            ],
            "memory_status": result.get("memory_status", "no_change"),
            "memory_events": [
                MemoryMutation(**item) for item in result.get("memory_events", [])
            ],
        }

    def _recall_memory(self, state: LongTermMemoryState) -> dict[str, Any]:
        if self._order_tool.query(state["current_message"]) is not None:
            return {"recalled_memories": [], "memory_status": "no_change"}
        try:
            memories = self._memory.search(
                state["current_message"], user_id=state["user_id"]
            )
        except MemoryUnavailableError:
            return {"recalled_memories": [], "memory_status": "read_degraded"}
        return {"recalled_memories": [item.__dict__ for item in memories]}

    def _query_business(self, state: LongTermMemoryState) -> dict[str, Any]:
        return {"business_result": self._order_tool.query(state["current_message"])}

    def _generate_answer(self, state: LongTermMemoryState) -> dict[str, Any]:
        memories = [MemoryRecord(**item) for item in state.get("recalled_memories", [])]
        answer = self._model.reply(
            _base_messages(state["messages"]),
            memories,
            state.get("business_result"),
        )
        return {"answer": answer, "messages": [AIMessage(content=answer)]}

    def _write_memory(self, state: LongTermMemoryState) -> dict[str, Any]:
        try:
            candidates = self._model.extract_candidates(
                state["current_message"], state["answer"]
            )
            mutations = self._memory.apply_candidates(
                user_id=state["user_id"],
                candidates=candidates,
                source_thread_id=state["thread_id"],
                observed_at=datetime.now(UTC),
            )
        # 模型、Embedding 或存储故障都不能吞掉已经生成的客服回复。
        except Exception:  # noqa: BLE001
            logger.exception("Long-term memory write degraded")
            return {"memory_status": "write_degraded", "memory_events": []}

        current_status = state.get("memory_status", "no_change")
        if current_status == "read_degraded":
            status: MemoryStatus = "read_degraded"
        elif any(item.event != "NOOP" for item in mutations):
            status = "written"
        else:
            status = "no_change"
        return {
            "memory_status": status,
            "memory_events": [item.__dict__ for item in mutations],
        }


def _base_messages(messages: Sequence[Any]) -> list[BaseMessage]:
    return [message for message in messages if isinstance(message, BaseMessage)]
