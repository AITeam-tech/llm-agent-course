from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver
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


class InMemoryCheckpointChat:
    """使用 LangGraph 内存 Checkpointer 保存不同 thread 的消息。"""

    def __init__(self, llm: QwenClient) -> None:
        builder = StateGraph(MessagesState)

        def call_model(state: MessagesState) -> dict[str, list[AIMessage]]:
            # InMemorySaver 已在本轮执行前恢复旧状态，MessagesState 又把本轮
            # 用户消息追加到了 messages，因此模型此时看到的是完整会话。
            messages = [_as_message_dict(item) for item in state["messages"]]
            answer = llm.reply(messages)

            # 只返回新回复。MessagesState 的消息 reducer 会把它追加到历史末尾，
            # 图执行结束后 InMemorySaver 再保存合并后的完整状态。
            return {"messages": [AIMessage(content=answer)]}

        builder.add_node("call_model", call_model)
        builder.add_edge(START, "call_model")
        builder.add_edge("call_model", END)

        # Checkpointer 必须随服务实例持续复用；如果每次请求都新建一个，上一轮
        # 状态就无处可取。它只保存在当前进程内，服务重启后会话自然消失。
        self.graph = builder.compile(checkpointer=InMemorySaver())

    def chat(
        self,
        *,
        user_id: str,
        session_id: str,
        message: str,
    ) -> dict[str, Any]:
        # 服务端把用户 ID 和会话 ID 组合成隔离键，避免不同用户使用
        # 同名会话时，Checkpointer 恢复到对方的消息状态。
        config = {"configurable": {"thread_id": f"{user_id}:{session_id}"}}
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
        """读取当前进程中该 thread 的最新 checkpoint，供页面刷新后恢复。"""
        config = {"configurable": {"thread_id": f"{user_id}:{session_id}"}}
        state = self.graph.get_state(config)
        values = state.values or {}
        messages = list(values.get("messages", []))
        return {"messages": [_as_message_dict(item) for item in messages]}
