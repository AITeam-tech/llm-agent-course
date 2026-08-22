from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from voice_agent_demo.config import Settings


class QwenChatClient:
    """OpenAI-compatible client; it only accepts and returns text."""

    def __init__(self, settings: Settings, system_prompt: str | None = None) -> None:
        from openai import OpenAI

        self.settings = settings
        self.system_prompt = system_prompt or settings.system_prompt
        self._client = OpenAI(
            api_key=settings.api_key,
            base_url=settings.llm_base_url,
        )

    def stream_reply(
        self,
        user_text: str,
        history: Sequence[dict[str, str]],
    ) -> Iterator[str]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            *history,
            {"role": "user", "content": user_text},
        ]
        stream = self._client.chat.completions.create(
            model=self.settings.llm_model,
            messages=messages,
            stream=True,
        )
        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content or ""
            if delta:
                yield delta
