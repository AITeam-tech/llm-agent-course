from __future__ import annotations

from contextlib import contextmanager
from threading import Lock
from typing import Annotated, Any, Iterator, TypedDict

import tiktoken
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from ..core import Message
from ..llm import QwenClient


TRIGGER_TOKENS = 120
KEEP_MESSAGES = 2

SEEDED_TRANSCRIPT: list[Message] = [
    {"role": "user", "content": "为什么我的订单还不发货？"},
    {"role": "assistant", "content": "请提供订单号。"},
    {"role": "user", "content": "订单号是 20260001。"},
    {"role": "assistant", "content": "已收到订单号。"},
    {"role": "user", "content": "送达地址没有变化，还是原来的地址。"},
    {"role": "assistant", "content": "好的，继续使用原地址。"},
    {"role": "user", "content": "联系电话也没有变化。"},
    {"role": "assistant", "content": "明白，联系电话保持不变。"},
    {"role": "user", "content": "周末家里没人，请不要周末送货。"},
    {"role": "assistant", "content": "好的，我会记住这个送达限制。"},
    {"role": "user", "content": "如果工作日送到前，麻烦提前联系。"},
    {"role": "assistant", "content": "好的，送达前需要提前联系。"},
]


class CompressionState(TypedDict, total=False):
    # messages 是会送给模型的工作上下文；压缩后只保留最近原文。
    messages: Annotated[list[BaseMessage], add_messages]
    # raw_messages 不参与压缩，用来展示原始会话与模型输入的边界。
    raw_messages: Annotated[list[BaseMessage], add_messages]
    summary: str
    pending_message: Message


def _as_message_dict(message: BaseMessage) -> Message:
    role = {
        "human": "user",
        "ai": "assistant",
        "system": "system",
    }.get(message.type, "system")
    return {"role": role, "content": str(message.content)}


def _to_base_message(message: Message) -> BaseMessage:
    if message["role"] == "user":
        return HumanMessage(content=message["content"])
    if message["role"] == "assistant":
        return AIMessage(content=message["content"])
    return SystemMessage(content=message["content"])


_ENCODING = tiktoken.get_encoding("o200k_base")


def estimate_tokens(messages: list[Message]) -> int:
    """估算消息 token；额外常量近似角色和消息边界开销。"""
    return sum(len(_ENCODING.encode(item["content"])) + 4 for item in messages)


class ContextCompressionChat:
    """在持久化 checkpoint 上滚动压缩模型上下文。"""

    def __init__(
        self,
        llm: QwenClient,
        checkpointer: BaseCheckpointSaver[str],
    ) -> None:
        self.llm = llm
        self.checkpointer = checkpointer
        builder = StateGraph(CompressionState)

        def sync_raw_messages(state: CompressionState) -> dict[str, Any]:
            pending_message = state.get("pending_message")
            if not pending_message:
                return {}

            raw_messages = list(state.get("raw_messages", []))
            working_messages = list(state.get("messages", []))
            if (
                not raw_messages
                and not state.get("summary")
                and len(working_messages) > 1
            ):
                # Demo 03 的旧 checkpoint 只有 messages。首次用相同 thread_id
                # 进入 Demo 04 时，把已恢复的完整会话升级为原始记录通道。
                return {"raw_messages": working_messages}

            return {"raw_messages": [_to_base_message(pending_message)]}

        def compress_context(state: CompressionState) -> dict[str, Any]:
            messages = list(state.get("messages", []))
            model_context: list[Message] = []
            if state.get("summary"):
                model_context.append(
                    {"role": "summary", "content": state["summary"]}
                )
            model_context.extend(_as_message_dict(item) for item in messages)

            # 触发线按模型真正会收到的“已有摘要 + 最近消息 + 当前消息”计算。
            if estimate_tokens(model_context) <= TRIGGER_TOKENS:
                return {}
            if len(messages) <= KEEP_MESSAGES:
                return {}

            old_messages = messages[:-KEEP_MESSAGES]
            new_summary = self.llm.summarize(
                [_as_message_dict(item) for item in old_messages],
                state.get("summary"),
            )

            # RemoveMessage 只裁掉工作上下文。raw_messages 仍保留原文，
            # 因而压缩 prompt 不会伪装成删除审计记录。
            return {
                "summary": new_summary,
                "messages": [RemoveMessage(id=item.id) for item in old_messages],
            }

        def call_model(state: CompressionState) -> dict[str, list[AIMessage]]:
            model_context: list[Message] = []
            if state.get("summary"):
                model_context.append(
                    {
                        "role": "system",
                        "content": f"较早对话摘要：{state['summary']}",
                    }
                )
            model_context.extend(
                _as_message_dict(item) for item in state.get("messages", [])
            )
            answer = self.llm.reply(model_context)

            # 两个通道分别追加回复：工作上下文可在未来被压缩，原始记录不裁剪。
            return {
                "messages": [AIMessage(content=answer)],
                "raw_messages": [AIMessage(content=answer)],
            }

        def route_action(_state: CompressionState, config: RunnableConfig) -> str:
            return str(config.get("configurable", {}).get("action", "chat"))

        builder.add_node("sync_raw_messages", sync_raw_messages)
        builder.add_node("compress_context", compress_context)
        builder.add_node("call_model", call_model)
        builder.add_conditional_edges(
            START,
            route_action,
            {"chat": "sync_raw_messages", "seed": END},
        )
        builder.add_edge("sync_raw_messages", "compress_context")
        builder.add_edge("compress_context", "call_model")
        builder.add_edge("call_model", END)
        self.graph = builder.compile(checkpointer=self.checkpointer)
        # 与 Demo 03 一致，单个教学进程串行调用共享的数据库连接。
        self._invoke_lock = Lock()

    @staticmethod
    def _thread_id(user_id: str, session_id: str) -> str:
        return f"{user_id}:{session_id}"

    def seed(self, *, user_id: str, session_id: str) -> dict[str, Any]:
        thread_id = self._thread_id(user_id, session_id)
        with self._invoke_lock:
            self.checkpointer.delete_thread(thread_id)
            messages = [_to_base_message(item) for item in SEEDED_TRANSCRIPT]
            result = self.graph.invoke(
                {
                    "messages": messages,
                    "raw_messages": [
                        _to_base_message(item) for item in SEEDED_TRANSCRIPT
                    ],
                    "summary": "",
                },
                config={"configurable": {"thread_id": thread_id, "action": "seed"}},
            )
        return self._view(result)

    def reset(self, *, user_id: str, session_id: str) -> dict[str, Any]:
        with self._invoke_lock:
            self.checkpointer.delete_thread(self._thread_id(user_id, session_id))
        return self._view({})

    def chat(
        self,
        *,
        user_id: str,
        session_id: str,
        message: str,
    ) -> dict[str, Any]:
        thread_id = self._thread_id(user_id, session_id)
        config = {"configurable": {"thread_id": thread_id, "action": "chat"}}
        with self._invoke_lock:
            before = self.graph.get_state(config).values
            result = self.graph.invoke(
                {
                    "messages": [HumanMessage(content=message)],
                    "pending_message": {"role": "user", "content": message},
                },
                config=config,
            )
        view = self._view(result, exclude_last_model_message=True)
        view["answer"] = str(result["raw_messages"][-1].content)
        view["compressed"] = result.get("summary", "") != before.get("summary", "")
        return view

    def _view(
        self,
        state: CompressionState,
        *,
        exclude_last_model_message: bool = False,
    ) -> dict[str, Any]:
        raw_messages = list(state.get("raw_messages", []))
        recent_messages = list(state.get("messages", []))
        if exclude_last_model_message:
            recent_messages = recent_messages[:-1]

        raw = [_as_message_dict(item) for item in raw_messages]
        model_context: list[Message] = []
        summary = state.get("summary", "")
        if summary:
            model_context.append(
                {"role": "summary", "content": summary}
            )
        model_context.extend(_as_message_dict(item) for item in recent_messages)
        raw_input = raw[:-1] if exclude_last_model_message else raw
        raw_tokens = estimate_tokens(raw_input)
        context_tokens = estimate_tokens(model_context)
        reduction = 0 if not raw_tokens else round((1 - context_tokens / raw_tokens) * 100)

        return {
            "raw_messages": raw,
            "model_context": model_context,
            "summary": summary,
            "metrics": {
                "raw_messages": len(raw_input),
                "context_messages": len(model_context),
                "raw_tokens": raw_tokens,
                "context_tokens": context_tokens,
                "reduction_percent": max(0, reduction),
            },
            "policy": {
                "trigger_tokens": TRIGGER_TOKENS,
                "keep_messages": KEEP_MESSAGES,
            },
        }


@contextmanager
def open_postgres_context_compression_chat(
    llm: QwenClient,
    connection_string: str,
) -> Iterator[ContextCompressionChat]:
    # 沿用 Demo 03 的 PostgreSQL checkpoint；相同 thread_id 可以直接恢复历史。
    with PostgresSaver.from_conn_string(connection_string) as checkpointer:
        checkpointer.setup()
        yield ContextCompressionChat(llm, checkpointer)
