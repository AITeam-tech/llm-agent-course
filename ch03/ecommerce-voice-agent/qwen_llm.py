"""Streaming Qwen Chat Completions adapter shared by voice and prompt experiments."""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import urlsplit

import httpx

from business_api import BusinessAPIClient, TOOL_DEFINITIONS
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
        business_client: BusinessAPIClient | None = None, tool_trace: list[dict] | None = None,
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
        self.business_client = business_client if business_client is not None else BusinessAPIClient()
        self.tool_trace = tool_trace

    async def stream_reply(self, messages: list[dict[str, str]]) -> AsyncGenerator[str, None]:
        # 对话来自可信入口；工具消息仅在本轮内部添加，不修改调用方历史。
        conversation = build_messages(messages, system_prompt=self.system_prompt)
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                plan = await client.post(
                    f"{self.base_url}/chat/completions", headers=headers,
                    json={"model": self.model, "messages": conversation, "stream": False,
                          "temperature": self.temperature, "tools": TOOL_DEFINITIONS,
                          "tool_choice": "auto"},
                )
                plan.raise_for_status()
                assistant = self._read_plan(plan)
                calls = assistant.get("tool_calls", [])
                if not calls:
                    # 缺信息的追问和一般咨询也来自模型，不用关键词模板代替。
                    yield assistant["content"]
                    return
                conversation.append(assistant)
                user_identifiers = {
                    token
                    for message in messages if message["role"] == "user"
                    for token in re.findall(r"[A-Za-z0-9_-]+", message["content"])
                }
                for call in calls:
                    result = await self._execute_tool(call, user_identifiers)
                    conversation.append({"role": "tool", "tool_call_id": call["id"],
                                         "content": json.dumps(result, ensure_ascii=False)})
                # 两个业务接口独立且不会提供新的可查询编号，一批调用足够。
                # 最终请求关闭工具，避免反复随机查询、无限循环和无依据的提前回复。
                async for part in self._stream_answer(client, conversation, headers):
                    yield part
        except httpx.HTTPStatusError as exc:
            raise QwenLLMError(f"模型接口返回 HTTP {exc.response.status_code}，请检查配置或稍后重试") from None
        except httpx.TimeoutException:
            raise QwenLLMError("模型请求超时，请稍后重试或调整 LLM_TIMEOUT") from None
        except httpx.HTTPError:
            raise QwenLLMError("无法连接模型服务，请检查网络和模型接口配置") from None
        except httpx.InvalidURL:
            raise QwenLLMError("模型接口地址无效，请检查 LLM_BASE_URL 或 QWEN_BASE_URL") from None

    @staticmethod
    def _read_plan(response: httpx.Response) -> dict[str, Any]:
        try:
            body = response.json()
            if not isinstance(body, dict) or body.get("error"):
                raise ValueError
            choices = body.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise ValueError
            choice = choices[0]
            message = choice.get("message")
            if not isinstance(message, dict) or message.get("role") != "assistant":
                raise ValueError
            content = message.get("content")
            if content is not None and not isinstance(content, str):
                raise ValueError
            calls = message.get("tool_calls", [])
            if calls is None:
                calls = []
            if not isinstance(calls, list) or len(calls) > 8:
                raise ValueError
            if not calls:
                if choice.get("finish_reason") != "stop" or not content or not content.strip():
                    raise ValueError
                return {"role": "assistant", "content": content}
            if choice.get("finish_reason") != "tool_calls":
                raise ValueError
            normalized, ids = [], set()
            for call in calls:
                if not isinstance(call, dict) or call.get("type") != "function":
                    raise ValueError
                call_id = call.get("id")
                function = call.get("function")
                if not isinstance(call_id, str) or not call_id.strip() or call_id in ids:
                    raise ValueError
                if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                    raise ValueError
                if not isinstance(function.get("arguments"), str):
                    raise ValueError
                ids.add(call_id)
                normalized.append({"id": call_id, "type": "function", "function": {
                    "name": function["name"], "arguments": function["arguments"]}})
            return {"role": "assistant", "content": content, "tool_calls": normalized}
        except (ValueError, TypeError, KeyError):
            raise QwenLLMError("模型返回了无效的工具规划响应，请确认模型支持工具调用后重试") from None

    async def _execute_tool(self, call: dict, user_identifiers: set[str]) -> dict:
        name = call["function"]["name"]
        source = {"query_order_status": "trade-system", "query_logistics_status": "logistics-system"}.get(name, "unknown")

        def failure(code, message):
            return {"ok": False, "source": source, "error": {"code": code, "message": message}}

        arguments = None
        try:
            arguments = json.loads(call["function"]["arguments"])
            if not isinstance(arguments, dict):
                raise ValueError
        except (ValueError, TypeError):
            result = failure("invalid_arguments", "查询参数格式无效，未执行查询。请核对所需单号。")
        else:
            if source == "unknown":
                result = failure("unknown_tool", "当前仅支持交易与物流状态查询，未执行该操作。")
            elif any(isinstance(arguments.get(key), str) and arguments[key] not in user_identifiers
                     for key in ("order_no", "logistics_no")):
                result = failure("unprovided_identifier", "查询单号未由用户提供，未执行查询。请先向用户确认单号。")
            else:
                result = await self.business_client.execute(name, arguments)
        if self.tool_trace is not None:
            self.tool_trace.append({"name": name, "arguments": arguments, "result": result})
        return result

    async def _stream_answer(self, client, conversation, headers) -> AsyncGenerator[str, None]:
        payload = {"model": self.model, "messages": conversation, "stream": True,
                   "temperature": self.temperature, "tools": TOOL_DEFINITIONS, "tool_choice": "none"}
        completed = False
        has_text = False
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
                    if choices == []:
                        continue  # 兼容单独发送的 usage 事件。
                    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                        raise ValueError
                    choice = choices[0]
                    delta = choice.get("delta", {})
                    if not isinstance(delta, dict) or delta.get("tool_calls"):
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
                    raise QwenLLMError("模型返回了无效的流式响应") from None
                if content:
                    has_text = has_text or bool(content.strip())
                    yield content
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
