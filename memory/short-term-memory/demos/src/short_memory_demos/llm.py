from __future__ import annotations

from langchain_core.messages import SystemMessage
from langchain_core.messages.utils import convert_to_messages
from langchain_openai import ChatOpenAI

from .config import settings
from .core import Message


SYSTEM_PROMPT = (
    "你是一个电商客服。你没有订单查询工具，也无法访问真实订单和物流系统。"
    "收到订单号后只能确认已收到，不得声称已查询，不得编造订单状态、"
    "发货时间或物流信息。请根据当前会话内容回答；缺少必要信息时直接向用户询问。"
    "回答简洁、自然，使用中文。"
)


class QwenClient:
    def __init__(self) -> None:
        self._client = ChatOpenAI(
            api_key=settings.qwen_api_key,
            base_url=settings.qwen_base_url,
            model=settings.qwen_model,
            temperature=0,
        )

    def reply(self, messages: list[Message]) -> str:
        result = self._client.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                *convert_to_messages(messages),
            ]
        )
        return self._text_content(result.content) or "我暂时无法生成回复。"

    @property
    def chat_model(self) -> ChatOpenAI:
        """暴露已配置的 LangChain 模型，供 Agent 中间件复用。"""
        return self._client

    @staticmethod
    def _text_content(content: object) -> str:
        # Qwen 的常规回复是字符串；若兼容端返回内容块，
        # 转成文本后仍能在教学页面上展示，不丢失响应。
        return content if isinstance(content, str) else str(content)
