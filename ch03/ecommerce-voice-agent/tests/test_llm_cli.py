"""离线验证真实请求结构、异常边界和 CLI 历史；不评价模型业务效果。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import app
from prompts import PROMPTS
from qwen_llm import QwenChatClient, QwenLLMError, llm_config_from_env, validate_llm_config

CONFIG = {"api_key": "unit-test-key", "model": "test-model", "base_url": "https://model.example/v1",
          "temperature": 0.4, "timeout": 2.0}
REAL_ASYNC_CLIENT = httpx.AsyncClient


def stream(text="请提供订单号。"):
    return ('data: ' + json.dumps({"choices": [{"delta": {"content": text}}]}) +
            '\n\ndata: [DONE]\n\n').encode()


def plan(text="请提供订单号。", tool_calls=None):
    message = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message,
                         "finish_reason": "tool_calls" if tool_calls else "stop"}]}


class ModelRequestTests(unittest.TestCase):
    def request_with(self, handler):
        return patch("qwen_llm.httpx.AsyncClient", side_effect=lambda **kw:
                     REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kw))

    def test_compare_uses_distinct_system_prompts_and_identical_model_input(self):
        requests = []
        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json=plan())
        with patch.dict(os.environ, {"SYSTEM_PROMPT": "应忽略的旧环境覆盖", "DEMO_MODE": "true"}), self.request_with(respond):
            result = app.compare("怎么还没发货？", config=CONFIG)
        self.assertEqual(set(result), {"minimal", "business"})
        self.assertEqual(len(requests), 2)
        self.assertEqual([r["messages"][0]["content"] for r in requests], list(PROMPTS.values()))
        self.assertEqual(requests[0]["messages"][1:], requests[1]["messages"][1:])
        for request in requests:
            self.assertEqual(request["model"], CONFIG["model"])
            self.assertEqual(request["temperature"], CONFIG["temperature"])
            self.assertFalse(request["stream"])
            self.assertEqual({tool["function"]["name"] for tool in request["tools"]},
                             {"query_order_status", "query_logistics_status"})
        self.assertEqual(requests[0]["tools"], requests[1]["tools"])

    def test_http_errors_do_not_expose_provider_body(self):
        with self.request_with(lambda r: httpx.Response(401, text="private-provider-content")):
            with self.assertRaisesRegex(QwenLLMError, "HTTP 401") as error:
                app.ask([{"role": "user", "content": "你好"}], config=CONFIG)
        self.assertNotIn("private-provider-content", str(error.exception))
        self.assertNotIn(CONFIG["api_key"], str(error.exception))

    def test_empty_malformed_and_truncated_streams_fail(self):
        calls = [{"id": "call_order", "type": "function", "function": {
            "name": "query_order_status", "arguments": '{"order_no":"A100"}'}}]
        failure = {"ok": False, "source": "trade-system", "error": {
            "code": "timeout", "message": "查询服务响应超时。"}}
        cases = [b'data: [DONE]\n\n', b'data: invalid\n\n',
                 b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
                 b'data: {"error":{"message":"private"}}\n\n',
                 b'data: {"choices":[{"delta":{"content":42}}]}\n\n']
        for reason in ("length", "content_filter", "tool_calls"):
            cases.append(('data: ' + json.dumps({"choices": [{"delta": {"content": "partial"},
                                                            "finish_reason": reason}]}) + '\n\ndata: [DONE]\n\n').encode())
        for body in cases:
            def respond(request):
                if json.loads(request.content)["stream"]:
                    return httpx.Response(200, content=body)
                return httpx.Response(200, json=plan(None, calls))
            with self.subTest(body=body), self.request_with(respond), patch("qwen_llm.BusinessAPIClient") as business:
                business.return_value.execute = AsyncMock(return_value=failure)
                with self.assertRaises(QwenLLMError):
                    app.ask([{"role": "user", "content": "查订单 A100"}], config=CONFIG)

    def test_timeout_returns_safe_error(self):
        def timeout(request):
            raise httpx.ReadTimeout("private request details", request=request)
        with self.request_with(timeout):
            with self.assertRaisesRegex(QwenLLMError, "超时"):
                app.ask([{"role": "user", "content": "你好"}], config=CONFIG)

    def test_configuration_aliases_and_validation(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "legacy-key", "QWEN_MODEL": "legacy",
                                    "DASHSCOPE_WORKSPACE_ID": "teaching-workspace"}, clear=True):
            config = validate_llm_config(llm_config_from_env())
            self.assertEqual(config["api_key"], "legacy-key")
            self.assertEqual(config["model"], "legacy")
            self.assertIn("teaching-workspace.cn-beijing", config["base_url"])
            with patch.dict(os.environ, {"LLM_API_KEY": "preferred-key", "LLM_MODEL": "preferred",
                                        "LLM_BASE_URL": "https://model.example/v1"}):
                config = validate_llm_config(llm_config_from_env())
                self.assertEqual(config["api_key"], "preferred-key")
                self.assertEqual(config["model"], "preferred")
                self.assertEqual(config["base_url"], "https://model.example/v1")
        for field, value in (("timeout", "nan"), ("timeout", 0), ("temperature", "inf"),
                             ("temperature", 3), ("base_url", "https://user:password@model.example/v1"),
                             ("base_url", "https://model.example:abc/v1")):
            with self.subTest(field=field, value=value), self.assertRaises(QwenLLMError):
                validate_llm_config({**CONFIG, field: value})


class CLITests(unittest.TestCase):
    def test_compare_keeps_visible_answer_when_other_version_fails(self):
        output = []
        with patch("app.ask", side_effect=["已取得的回答", QwenLLMError("超时")]) as ask:
            with self.assertRaisesRegex(RuntimeError, "business"):
                app.compare("测试问题", config=CONFIG, output_fn=output.append)
        self.assertEqual(ask.call_count, 2)
        self.assertIn("已取得的回答", "\n".join(output))
        self.assertIn("[business] 调用失败", "\n".join(output))

    def test_preview_does_not_load_env_or_call_model(self):
        output = io.StringIO()
        with patch("app.load_project_env") as env, patch("app.validated_config") as config, patch("app.ask") as ask, contextlib.redirect_stdout(output):
            self.assertEqual(app.main(["preview", "--text", "我要退款。"]), 0)
        env.assert_not_called()
        config.assert_not_called()
        ask.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())[-1], {"role": "user", "content": "我要退款。"})

    def test_chat_keeps_successful_turns_and_clears_history(self):
        inputs = iter(["我要退款。", "A100，还没发货。", "/clear", "我要投诉。", "/exit"])
        calls = []
        def ask(history, version, *, config):
            calls.append([dict(m) for m in history])
            return "请说明您的诉求。"
        with patch("app.ask", side_effect=ask):
            app.chat(config=CONFIG, input_fn=lambda _: next(inputs), output_fn=lambda _: None)
        self.assertEqual([len(h) for h in calls], [1, 3, 1])
        self.assertEqual(calls[1][0]["content"], "我要退款。")
        self.assertEqual(calls[1][1]["role"], "assistant")
        self.assertEqual(calls[2][0]["content"], "我要投诉。")

    def test_failed_chat_turn_is_not_persisted(self):
        inputs = iter(["失败问题", "重新提问", "/exit"])
        seen = []
        def ask(history, version, *, config):
            seen.append([dict(m) for m in history])
            if len(seen) == 1:
                raise QwenLLMError("模型请求超时")
            return "收到。"
        with patch("app.ask", side_effect=ask):
            app.chat(config=CONFIG, input_fn=lambda _: next(inputs), output_fn=lambda _: None)
        self.assertEqual(seen[1], [{"role": "user", "content": "重新提问"}])

    def test_env_is_explicitly_project_local(self):
        with patch("app.load_dotenv") as load:
            app.load_project_env()
        load.assert_called_once_with(app.BASE_DIR / ".env", override=False)


if __name__ == "__main__":
    unittest.main()
