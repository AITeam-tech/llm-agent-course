"""Streaming Qwen Chat Completions adapter."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncGenerator
from typing import Any

import httpx


class QwenLLMError(RuntimeError):
    pass


class QwenChatClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        system_prompt: str,
        workspace_id: str = "",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.system_prompt = system_prompt
        self.workspace_id = workspace_id.strip()

    async def stream_reply(
        self, messages: list[dict[str, str]]
    ) -> AsyncGenerator[str, None]:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": self.system_prompt}, *messages],
            "stream": True,
            "temperature": 0.4,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        # Workspace-scoped Bailian endpoints accept this header and it also
        # keeps the request bound to the same business space as ASR/TTS.
        if self.workspace_id:
            headers["X-DashScope-WorkSpace"] = self.workspace_id
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            event: dict[str, Any] = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        delta = (event.get("choices") or [{}])[0].get("delta", {})
                        content = delta.get("content")
                        if content:
                            yield content
        except httpx.HTTPError as exc:
            raise QwenLLMError(f"Qwen request failed: {exc}") from exc


class MockLLM:
    async def stream_reply(self, messages: list[dict[str, str]]) -> AsyncGenerator[str, None]:
        user_text = messages[-1]["content"] if messages else ""
        answer = f"我听到了：{user_text}。这是最小闭环演示，接入真实凭据后会由通义千问生成回答。"
        for token in answer:
            yield token


def llm_config_from_env() -> dict[str, str]:
    return {
        "api_key": os.getenv("DASHSCOPE_API_KEY", ""),
        "model": os.getenv("QWEN_MODEL", "qwen-plus"),
        "base_url": os.getenv(
            "QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ),
    }
