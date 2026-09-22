"""Streaming Qwen Chat Completions adapter shared by voice and prompt experiments."""

from __future__ import annotations

import json
import math
import os
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import urlsplit

import httpx

from prompts import build_messages


class QwenLLMError(RuntimeError):
    pass


def llm_config_from_env() -> dict[str, Any]:
    """统一解析 CLI 与语音服务的模型配置，不读取其他项目文件。"""
    workspace = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    default_base = (
        f"https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
        if workspace else "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    return {
        "api_key": os.getenv("LLM_API_KEY", "").strip() or os.getenv("DASHSCOPE_API_KEY", "").strip(),
        "model": os.getenv("LLM_MODEL", "").strip() or os.getenv("QWEN_MODEL", "").strip() or "qwen-plus",
        "base_url": os.getenv("LLM_BASE_URL", "").strip() or os.getenv("QWEN_BASE_URL", "").strip() or default_base,
        "temperature": os.getenv("LLM_TEMPERATURE", "0.4"),
        "timeout": os.getenv("LLM_TIMEOUT", "60"),
    }


def validate_llm_config(config: dict[str, Any]) -> dict[str, Any]:
    result = dict(config)
    for field in ("api_key", "model", "base_url"):
        value = result.get(field)
        if not isinstance(value, str) or not value.strip() or "替换" in value or value == "sk-replace-me":
            raise QwenLLMError(
                f"缺少有效模型配置 {field}；请按本项目 .env.example 创建并填写 .env"
            )
        result[field] = value.strip()
    try:
        url = urlsplit(result["base_url"])
        url.port  # 非数字端口和超出范围的端口会在这里被拒绝。
        valid_url = url.scheme in ("http", "https") and url.hostname and not (
            url.username or url.password or url.query or url.fragment
        )
        if not valid_url:
            raise ValueError
        result["base_url"] = result["base_url"].rstrip("/")
        result["temperature"] = float(result.get("temperature", 0.4))
        result["timeout"] = float(result.get("timeout", 60))
        if not math.isfinite(result["temperature"]) or not 0 <= result["temperature"] <= 2:
            raise ValueError
        if not math.isfinite(result["timeout"]) or result["timeout"] <= 0:
            raise ValueError
    except (TypeError, ValueError):
        raise QwenLLMError("模型地址、LLM_TEMPERATURE（0～2）或 LLM_TIMEOUT（正数秒）配置无效") from None
    return {name: result[name] for name in ("api_key", "model", "base_url", "temperature", "timeout")}


class QwenChatClient:
    def __init__(
        self, api_key: str, model: str, base_url: str, system_prompt: str,
        *, temperature: float = 0.4, timeout: float = 60.0,
    ) -> None:
        config = validate_llm_config({
            "api_key": api_key, "model": model, "base_url": base_url,
            "temperature": temperature, "timeout": timeout,
        })
        self.api_key = config["api_key"]
        self.model = config["model"]
        self.base_url = config["base_url"]
        self.temperature = config["temperature"]
        self.timeout = config["timeout"]
        self.system_prompt = system_prompt

    async def stream_reply(self, messages: list[dict[str, str]]) -> AsyncGenerator[str, None]:
        payload = {
            "model": self.model,
            "messages": build_messages(messages, system_prompt=self.system_prompt),
            "stream": True,
            "temperature": self.temperature,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        completed = False
        has_text = False
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            completed = True
                            break
                        try:
                            event = json.loads(data)
                            if not isinstance(event, dict) or event.get("error"):
                                raise ValueError
                            choices = event.get("choices")
                            if choices == []:  # 某些兼容服务单独发送 usage 统计。
                                continue
                            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                                raise ValueError
                            choice = choices[0]
                            delta = choice.get("delta", {})
                            if not isinstance(delta, dict):
                                raise ValueError
                            content = delta.get("content")
                            if content is not None and not isinstance(content, str):
                                raise ValueError
                            reason = choice.get("finish_reason")
                            if reason is not None and reason != "stop":
                                raise QwenLLMError("模型回答未完整结束，可能达到长度限制或被过滤，请调整请求后重试")
                            if reason == "stop":
                                completed = True
                        except (ValueError, TypeError):
                            # 不把服务端原始响应写入异常、报告或日志。
                            raise QwenLLMError("模型返回了无效的流式响应") from None
                        if content:
                            has_text = has_text or bool(content.strip())
                            yield content
        except httpx.HTTPStatusError as exc:
            raise QwenLLMError(f"模型接口返回 HTTP {exc.response.status_code}，请检查配置或稍后重试") from None
        except httpx.TimeoutException:
            raise QwenLLMError("模型请求超时，请稍后重试或调整 LLM_TIMEOUT") from None
        except httpx.HTTPError:
            raise QwenLLMError("无法连接模型服务，请检查网络和模型接口配置") from None
        except httpx.InvalidURL:
            raise QwenLLMError("模型接口地址无效，请检查 LLM_BASE_URL 或 QWEN_BASE_URL") from None
        if not completed:
            raise QwenLLMError("模型响应中断，未收到结束标记，请重试")
        if not has_text:
            raise QwenLLMError("模型未返回有效文本，请重试")


class MockLLM:
    async def stream_reply(self, messages: list[dict[str, str]]) -> AsyncGenerator[str, None]:
        user_text = messages[-1]["content"] if messages else ""
        answer = f"我听到了：{user_text}。这是最小闭环演示，接入真实凭据后会由通义千问生成回答。"
        for token in answer:
            yield token
