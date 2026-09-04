"""LangGraph 对话编排：串联召回、业务查询、回答生成和记忆写回。"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph

from .llm import AgentModel
from .memory import MemoryBackend, MemoryUnavailableError
from .models import MemoryMutation, MemoryRecord, MemoryStatus
from .tools import TeachingOrderTool

logger = logging.getLogger(__name__)


class LongTermMemoryState(MessagesState):
    """一次图执行中流转的状态。

    ``messages`` 由 ``MessagesState`` 提供并通过 PostgresSaver 按 thread 保存；
    其余字段只描述当前轮的身份、外部查询结果和长期记忆处理结果。
    """

    user_id: str
    thread_id: str
    current_message: str
    recalled_memories: list[dict[str, Any]]
    business_result: str | None
    answer: str
    memory_status: MemoryStatus
    memory_events: list[dict[str, str]]


class LongTermMemoryChat:
    """电商客服对话入口。

    PostgreSQL checkpointer 保存同一 thread 内的短期消息历史；MemoryBackend
    只保存跨 thread 复用的稳定偏好。两类状态刻意分开，避免把完整对话历史
    当成长记忆永久保存。
    """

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

        # 节点顺序体现数据依赖：先取长期偏好和业务事实，再从本轮用户原话中
        # 提取并写入候选，最后根据真实写入结果生成回答。
        builder = StateGraph(LongTermMemoryState)
        builder.add_node("recall_memory", self._recall_memory)
        builder.add_node("query_business", self._query_business)
        builder.add_node("generate_answer", self._generate_answer)
        builder.add_node("write_memory", self._write_memory)
        builder.add_edge(START, "query_business")
        builder.add_edge("query_business", "recall_memory")
        builder.add_edge("recall_memory", "write_memory")
        builder.add_edge("write_memory", "generate_answer")
        builder.add_edge("generate_answer", END)
        self.graph = builder.compile(checkpointer=checkpointer)

    def chat(
        self,
        *,
        user_id: str,
        thread_id: str,
        message: str,
    ) -> dict[str, Any]:
        """执行一轮对话，并返回适合 API 层序列化的领域对象。"""

        # checkpointer 的 thread_id 同时包含 user_id，防止两个用户使用相同前端
        # Thread ID 时共享短期消息历史。对外仍返回用户输入的原始 thread_id。
        config = {"configurable": {"thread_id": f"{user_id}:{thread_id}"}}
        # 当前 Demo 使用同步图和同一个 PostgresSaver 连接。串行 invoke 可以避免
        # 多个请求并发操作同一连接及同一 thread checkpoint。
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

    def history(self, *, user_id: str, thread_id: str) -> list[dict[str, str]]:
        """从 checkpoint 恢复一个用户 thread 中可展示的对话消息。"""

        config = {"configurable": {"thread_id": f"{user_id}:{thread_id}"}}
        with self._invoke_lock:
            snapshot = self.graph.get_state(config)
        history = []
        for message in _base_messages(snapshot.values.get("messages", [])):
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                role = "assistant"
            else:
                continue
            history.append({"role": role, "content": str(message.content)})
        return history

    def _recall_memory(self, state: LongTermMemoryState) -> dict[str, Any]:
        """按当前问题做向量召回；召回故障时进入可观测的降级状态。"""

        # 模型已选择业务工具时跳过长期记忆，避免历史偏好被误用为实时交易状态。
        if state.get("business_result") is not None:
            return {"recalled_memories": [], "memory_status": "no_change"}
        try:
            memories = self._memory.search(
                state["current_message"], user_id=state["user_id"]
            )
        except MemoryUnavailableError:
            return {"recalled_memories": [], "memory_status": "read_degraded"}
        return {"recalled_memories": [item.__dict__ for item in memories]}

    def _query_business(self, state: LongTermMemoryState) -> dict[str, Any]:
        """由模型选择是否调用业务工具，再由代码注入可信用户身份执行。"""

        query = self._model.select_business_query(state["current_message"])
        if query is None:
            return {"business_result": None}
        return {
            "business_result": self._order_tool.query(
                query, user_id=state["user_id"]
            )
        }

    def _generate_answer(self, state: LongTermMemoryState) -> dict[str, Any]:
        """把短期消息、召回偏好和业务事实一起交给回答模型。"""

        memories = [MemoryRecord(**item) for item in state.get("recalled_memories", [])]
        answer = self._model.reply(
            _base_messages(state["messages"]),
            memories,
            state.get("business_result"),
            state.get("memory_status", "no_change"),
            [MemoryMutation(**item) for item in state.get("memory_events", [])],
        )
        return {"answer": answer, "messages": [AIMessage(content=answer)]}

    def _write_memory(self, state: LongTermMemoryState) -> dict[str, Any]:
        """从本轮表达提取候选，并执行去重、更新或删除。"""

        # 已命中业务工具的订单、支付、物流等请求不参与长期记忆提取。
        if state.get("business_result") is not None:
            return {"memory_status": "no_change", "memory_events": []}
        try:
            candidates = self._model.extract_candidates(state["current_message"])
            # observed_at 表示应用实际观察到用户表达的时间，source_thread_id
            # 表示证据来自哪个会话。它们与 Mem0 自动生成的 created_at 不同：
            # created_at 只是文档首次落库时间，不能冒充用户表达时间。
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

        # 召回降级优先保留，避免后续写入成功把本轮曾发生的读取故障覆盖掉。
        # NOOP 只是确认已有值相同，不应在页面上显示成“记忆已更新”。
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
    """过滤 LangGraph 状态中的非消息对象，保持模型输入类型稳定。"""

    return [message for message in messages if isinstance(message, BaseMessage)]
