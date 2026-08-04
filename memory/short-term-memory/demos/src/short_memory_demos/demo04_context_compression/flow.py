from __future__ import annotations

from contextlib import contextmanager
from threading import Lock
from typing import Any, Iterator

from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver

from ..core import Message
from ..llm import SYSTEM_PROMPT


TRIGGER_TOKENS = 120
TRIGGER_MESSAGES = 6
KEEP_MESSAGES = 2

SUMMARY_PROMPT = """请压缩下面这段电商客服对话，保留用户诉求、订单号、明确约束、客服承诺和未完成问题，不要补充原文没有的事实。
摘要控制在 80 个汉字以内，直接输出一段摘要，不要分点。

对话：
{messages}

请输出更新后的会话摘要。"""

def _as_message_dict(message: BaseMessage) -> Message:
    role = {
        "human": "user",
        "ai": "assistant",
        "system": "system",
    }.get(message.type, "system")
    if message.additional_kwargs.get("lc_source") == "summarization":
        role = "summary"
    return {"role": role, "content": str(message.content)}


class ContextCompressionChat:
    """用官方 SummarizationMiddleware 压缩持久化 Agent state。"""

    def __init__(
        self,
        model: BaseChatModel,
        checkpointer: BaseCheckpointSaver[str],
    ) -> None:
        self.middleware = SummarizationMiddleware(
            model=model,
            trigger=[
                ("tokens", TRIGGER_TOKENS),
                ("messages", TRIGGER_MESSAGES),
            ],
            keep=("messages", KEEP_MESSAGES),
            summary_prompt=SUMMARY_PROMPT,
        )
        self.agent = create_agent(
            model=model,
            tools=[],
            system_prompt=SYSTEM_PROMPT,
            # 中间件会清空旧 messages，再写回“摘要 + 最近消息”。
            middleware=[self.middleware],
            checkpointer=checkpointer,
        )
        self.checkpointer = checkpointer
        self._invoke_lock = Lock()

    @staticmethod
    def _thread_config(user_id: str, session_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": f"{user_id}:{session_id}"}}

    def reset(self, *, user_id: str, session_id: str) -> dict[str, Any]:
        config = self._thread_config(user_id, session_id)
        with self._invoke_lock:
            self.checkpointer.delete_thread(config["configurable"]["thread_id"])
        return self._view({}, before_messages=[])

    def chat(
        self,
        *,
        user_id: str,
        session_id: str,
        message: str,
    ) -> dict[str, Any]:
        config = self._thread_config(user_id, session_id)
        with self._invoke_lock:
            before = self.agent.get_state(config).values
            before_messages = list(before.get("messages", []))
            result = self.agent.invoke(
                {"messages": [{"role": "user", "content": message}]},
                config=config,
            )

        view = self._view(
            result,
            before_messages=before_messages,
            current_message=message,
            exclude_last_response=True,
        )
        view["answer"] = str(result["messages"][-1].content)
        view["compressed"] = self._summary_id(
            result["messages"]
        ) != self._summary_id(before_messages)
        return view

    def _view(
        self,
        state: dict[str, Any],
        *,
        before_messages: list[BaseMessage],
        current_message: str | None = None,
        exclude_last_response: bool = False,
    ) -> dict[str, Any]:
        messages = list(state.get("messages", []))
        model_context = messages[:-1] if exclude_last_response else messages
        before_input = list(before_messages)
        if current_message is not None:
            before_input.append(HumanMessage(content=current_message))
        before_tokens = self._estimate(before_input)
        context_tokens = self._estimate(model_context)
        reduction = (
            0
            if not before_tokens
            else round((1 - context_tokens / before_tokens) * 100)
        )
        return {
            "messages": [_as_message_dict(item) for item in messages],
            "model_context": [_as_message_dict(item) for item in model_context],
            "metrics": {
                "before_messages": len(before_input),
                "context_messages": len(model_context),
                "before_tokens": before_tokens,
                "context_tokens": context_tokens,
                "reduction_percent": max(0, reduction),
            },
            "policy": {
                "trigger_tokens": TRIGGER_TOKENS,
                "trigger_messages": TRIGGER_MESSAGES,
                "keep_messages": KEEP_MESSAGES,
            },
        }

    @staticmethod
    def _summary_id(messages: list[BaseMessage]) -> str | None:
        for message in messages:
            if message.additional_kwargs.get("lc_source") == "summarization":
                return message.id
        return None

    def _estimate(self, messages: list[BaseMessage]) -> int:
        return self.middleware.token_counter(messages)


@contextmanager
def open_postgres_context_compression_chat(
    model: BaseChatModel,
    connection_string: str,
) -> Iterator[ContextCompressionChat]:
    with PostgresSaver.from_conn_string(connection_string) as checkpointer:
        checkpointer.setup()
        yield ContextCompressionChat(model, checkpointer)
