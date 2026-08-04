from __future__ import annotations

from .core import Message
from .llm import QwenClient


SUMMARY_PREFIX = "较早对话摘要："
SUMMARY_TRIGGER_MESSAGES = 6
SUMMARY_KEEP_MESSAGES = 2


def compress_messages(
    llm: QwenClient,
    messages: list[Message],
    *,
    trigger: int = SUMMARY_TRIGGER_MESSAGES,
    keep: int = SUMMARY_KEEP_MESSAGES,
) -> list[Message]:
    """达到阈值后，用一条摘要替换较早的会话消息。"""
    summary = next(
        (
            item["content"].removeprefix(SUMMARY_PREFIX)
            for item in messages
            if item["role"] == "system" and item["content"].startswith(SUMMARY_PREFIX)
        ),
        None,
    )
    conversation = [
        item
        for item in messages
        if not (item["role"] == "system" and item["content"].startswith(SUMMARY_PREFIX))
    ]
    if len(conversation) < trigger:
        return messages

    older = conversation[:-keep]
    recent = conversation[-keep:]
    new_summary = llm.summarize(older, summary)
    return [
        {"role": "system", "content": f"{SUMMARY_PREFIX}{new_summary}"},
        *recent,
    ]
