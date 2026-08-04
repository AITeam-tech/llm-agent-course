from __future__ import annotations

from openai import OpenAI

from .config import settings
from .core import Message


SYSTEM_PROMPT = (
    "你是一个电商客服。请根据当前会话内容回答，不要编造订单或物流信息；"
    "缺少必要信息时直接向用户询问。回答简洁、自然，使用中文。"
)


class QwenClient:
    def __init__(self) -> None:
        self.enabled = bool(settings.qwen_api_key)
        self._client = (
            OpenAI(
                api_key=settings.qwen_api_key,
                base_url=settings.qwen_base_url,
            )
            if self.enabled
            else None
        )

    def reply(self, messages: list[Message]) -> str:
        if self._client is None:
            return self._fallback(messages)

        result = self._client.chat.completions.create(
            model=settings.qwen_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                *messages,
            ],
            temperature=0.2,
        )
        return result.choices[0].message.content or "我暂时无法生成回复。"

    def summarize(self, messages: list[Message], previous_summary: str | None) -> str:
        if self._client is None:
            return self._fallback_summary(messages, previous_summary)

        summary_prompt: list[Message] = [
            {
                "role": "system",
                "content": (
                    "请压缩这段客服会话。保留用户诉求、已经明确的信息、"
                    "客服承诺和未完成问题；不要补充原文没有的事实。"
                ),
            }
        ]
        if previous_summary:
            summary_prompt.append(
                {"role": "system", "content": f"已有摘要：{previous_summary}"}
            )
        summary_prompt.extend(messages)
        summary_prompt.append({"role": "user", "content": "请输出更新后的会话摘要。"})
        result = self._client.chat.completions.create(
            model=settings.qwen_model,
            messages=summary_prompt,
            temperature=0,
        )
        return result.choices[0].message.content or previous_summary or ""

    @staticmethod
    def _fallback(messages: list[Message]) -> str:
        user_messages = [item["content"] for item in messages if item["role"] == "user"]
        if not user_messages:
            return "请告诉我需要处理的问题。"
        current = user_messages[-1]
        if current.isdigit() and len(current) == 8:
            earlier_messages = user_messages[:-1]
            if any("发货" in item or "订单" in item for item in earlier_messages):
                return f"我记得你在询问发货问题，已收到订单号 {current}。"
            return f"已收到编号 {current}，请说明需要查询的问题。"
        return "我可以帮你查询发货进度，请提供订单号。"

    @staticmethod
    def _fallback_summary(messages: list[Message], previous_summary: str | None) -> str:
        parts = [previous_summary] if previous_summary else []
        parts.extend(
            f"{'用户' if item['role'] == 'user' else '客服'}：{item['content']}"
            for item in messages
            if item["role"] in {"user", "assistant"}
        )
        return "；".join(filter(None, parts))
