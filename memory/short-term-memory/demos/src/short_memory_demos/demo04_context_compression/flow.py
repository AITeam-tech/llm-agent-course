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

# 摘要会替代早期原文，因此提示词必须明确哪些信息不能丢、哪些事实不能编造。
SUMMARY_PROMPT = """请压缩下面这段电商客服对话，保留用户诉求、订单号、明确约束、客服承诺和未完成问题，不要补充原文没有的事实。
摘要控制在 80 个汉字以内，直接输出一段摘要，不要分点。

对话：
{messages}

请输出更新后的会话摘要。"""


def _as_message_dict(message: BaseMessage) -> Message:
    """把 LangChain 消息转换成页面使用的简单结构。"""
    role = {
        "human": "user",
        "ai": "assistant",
        "system": "system",
    }.get(message.type, "system")
    # SummarizationMiddleware 生成的是带标记的 HumanMessage。
    # 页面单独显示为 summary，避免把摘要误认为用户输入。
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
        # trigger 列表中的条件是 OR：token 或消息数任一达到阈值就压缩。
        # keep 表示压缩发生时仍原样保留最靠后的 2 条消息。
        self.middleware = SummarizationMiddleware(
            model=model,
            trigger=[
                ("tokens", TRIGGER_TOKENS),
                ("messages", TRIGGER_MESSAGES),
            ],
            keep=("messages", KEEP_MESSAGES),
            summary_prompt=SUMMARY_PROMPT,
        )
        # create_agent 负责把模型、中间件和 checkpointer 串成完整调用链：
        # 恢复 checkpoint -> 追加用户消息 -> 必要时压缩 -> 调模型 -> 保存新 state。
        self.agent = create_agent(
            model=model,
            tools=[],
            system_prompt=SYSTEM_PROMPT,
            # 压缩时中间件会清空旧 messages，再写回“摘要 + 最近消息”。
            middleware=[self.middleware],
            checkpointer=checkpointer,
        )
        self.checkpointer = checkpointer
        # PostgresSaver 在这个教学进程中复用同一连接，串行访问可避免并发调用互相干扰。
        self._invoke_lock = Lock()

    @staticmethod
    def _thread_config(user_id: str, session_id: str) -> RunnableConfig:
        # 与 Demo 03 保持完全相同的 thread_id，Demo 04 才能直接恢复其 checkpoint。
        return {"configurable": {"thread_id": f"{user_id}:{session_id}"}}

    def reset(self, *, user_id: str, session_id: str) -> dict[str, Any]:
        config = self._thread_config(user_id, session_id)
        with self._invoke_lock:
            # 只删除当前 thread，不影响其他用户或其他 Session。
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
            # invoke 前先取一份 state，用于展示压缩前规模并判断本轮是否产生新摘要。
            before = self.agent.get_state(config).values
            before_messages = list(before.get("messages", []))
            # 这里不需要手动读取、拼接或保存历史消息，checkpointer 会按 thread_id 完成。
            result = self.agent.invoke(
                {"messages": [{"role": "user", "content": message}]},
                config=config,
            )

        # result 已包含本轮 AI 回复。右侧“模型输入”需要排除这条刚生成的回复。
        view = self._view(
            result,
            before_messages=before_messages,
            current_message=message,
            exclude_last_response=True,
        )
        view["answer"] = str(result["messages"][-1].content)
        # 比较摘要消息 ID，而不是比较摘要文本；即使两次摘要内容相同，
        # 只要中间件本轮重新生成并替换了摘要，也能准确标记为已压缩。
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

        # 压缩前口径是“调用前 checkpoint + 本轮用户消息”，正好对应中间件检查的输入。
        before_input = list(before_messages)
        if current_message is not None:
            before_input.append(HumanMessage(content=current_message))

        # 两边复用中间件的 token_counter，避免页面指标和实际触发逻辑使用不同算法。
        before_tokens = self._estimate(before_input)
        context_tokens = self._estimate(model_context)
        reduction = (
            0
            if not before_tokens
            else round((1 - context_tokens / before_tokens) * 100)
        )
        return {
            # 仅随本轮响应返回，用于页面演示压缩过程，不会写回 checkpoint。
            "before_context": [_as_message_dict(item) for item in before_input],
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
        # LangChain 用 lc_source 标记摘要消息，不依赖消息正文或固定位置判断。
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
    # 沿用 Demo 03 的 PostgreSQL schema 和默认 checkpoint namespace。
    with PostgresSaver.from_conn_string(connection_string) as checkpointer:
        # setup() 负责确保官方 checkpoint 表存在；生产环境通常应交给迁移流程。
        checkpointer.setup()
        yield ContextCompressionChat(model, checkpointer)
