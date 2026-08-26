from __future__ import annotations

from contextlib import contextmanager
from threading import Lock
from typing import Any, Iterator

from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, MessagesState, StateGraph

from ..core import Message
from ..llm import QwenClient


def _as_message_dict(message: BaseMessage) -> Message:
    role = {
        "human": "user",
        "ai": "assistant",
        "system": "system",
    }.get(message.type, "system")
    return {"role": role, "content": str(message.content)}


class PostgresCheckpointChat:
    """使用可持久化 Checkpointer 保存不同 thread 的消息。"""

    def __init__(
        self,
        llm: QwenClient,
        checkpointer: BaseCheckpointSaver[str],
    ) -> None:
        builder = StateGraph(MessagesState)

        def call_model(state: MessagesState) -> dict[str, list[AIMessage]]:
            # PostgresSaver 在本轮执行前恢复旧 checkpoint，MessagesState 再把
            # 当前用户消息追加进去，因此模型收到的是跨进程保存的完整会话。
            messages = [_as_message_dict(item) for item in state["messages"]]
            answer = llm.reply(messages)
            return {"messages": [AIMessage(content=answer)]}

        builder.add_node("call_model", call_model)
        builder.add_edge(START, "call_model")
        builder.add_edge("call_model", END)

        self.graph = builder.compile(checkpointer=checkpointer)
        # 单个教学进程复用同一数据库连接，串行化同一时刻的图调用。
        self._invoke_lock = Lock()

    def chat(
        self,
        *,
        user_id: str,
        session_id: str,
        message: str,
    ) -> dict[str, Any]:
        # 用户 ID 参与 thread_id，避免不同用户使用相同 Session ID 时串话。
        config = {"configurable": {"thread_id": f"{user_id}:{session_id}"}}
        with self._invoke_lock:
            result = self.graph.invoke(
                {"messages": [{"role": "user", "content": message}]},
                config=config,
            )

        messages = list(result["messages"])
        return {
            "answer": str(messages[-1].content),
            "messages": [_as_message_dict(item) for item in messages],
        }

    def history(self, *, user_id: str, session_id: str) -> dict[str, Any]:
        """读取最新 checkpoint，供页面刷新后恢复已持久化的消息。"""
        config = {"configurable": {"thread_id": f"{user_id}:{session_id}"}}
        state = self.graph.get_state(config)
        values = state.values or {}
        messages = list(values.get("messages", []))
        return {"messages": [_as_message_dict(item) for item in messages]}


@contextmanager
def open_postgres_checkpoint_chat(
    llm: QwenClient,
    connection_string: str,
) -> Iterator[PostgresCheckpointChat]:
    # 连接与 FastAPI 生命周期保持一致；退出服务时由上下文管理器关闭。
    with PostgresSaver.from_conn_string(connection_string) as checkpointer:
        # setup() 创建并迁移 LangGraph 所需表。生产环境可改为独立迁移步骤。
        checkpointer.setup()
        yield PostgresCheckpointChat(llm, checkpointer)
