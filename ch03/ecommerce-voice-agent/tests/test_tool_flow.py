"""离线验证工具编排、事实传递和错误边界；固定模型响应不用于评价模型效果。"""
from __future__ import annotations

import asyncio
import copy
import json
import unittest
from unittest.mock import patch

import httpx

from business_api import BusinessAPIClient
from prompts import PROMPTS
from qwen_llm import QwenChatClient, QwenLLMError


CONFIG = {"api_key": "unit-test-key", "model": "test-model",
          "base_url": "https://model.example/v1", "temperature": 0.4, "timeout": 2.0}
REAL_ASYNC_CLIENT = httpx.AsyncClient


def tool_call(name="query_order_status", arguments=None, call_id="call_order"):
    if arguments is None:
        arguments = {"order_no": "A100"}
    return {"id": call_id, "type": "function", "function": {
        "name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}


def plan(calls=None, text=None):
    message = {"role": "assistant", "content": text}
    if calls is not None:
        message["tool_calls"] = calls
    return {"choices": [{"message": message,
                         "finish_reason": "tool_calls" if calls else "stop"}]}


def sse(text="查询服务返回了演示结果。", *, done=True, delta=None):
    event = {"choices": [{"delta": delta if delta is not None else {"content": text}}]}
    body = "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
    if done:
        body += "data: [DONE]\n\n"
    return body.encode()


class RecordingBusiness:
    def __init__(self, result=None):
        self.calls = []
        self.result = result if result is not None else {
            "ok": True, "source": "trade-system", "data": {
                "order_no": "A100", "status": "PAID", "status_name": "已支付",
                "queried_at": "2026-09-25T10:00:00+00:00", "mock": True}}

    async def execute(self, name, arguments):
        self.calls.append((name, copy.deepcopy(arguments)))
        return copy.deepcopy(self.result)


class ToolFlowTests(unittest.TestCase):
    def model_transport(self, handler):
        transport = httpx.MockTransport(handler)

        def client(**kwargs):
            # httpx 是共享模块；保留业务适配器自己的 MockTransport。
            kwargs.setdefault("transport", transport)
            return REAL_ASYNC_CLIENT(**kwargs)

        return patch("qwen_llm.httpx.AsyncClient", side_effect=client)

    def collect(self, client, history):
        async def run():
            return "".join([part async for part in client.stream_reply(history)])
        return asyncio.run(run())

    def client(self, business=None, trace=None):
        return QwenChatClient(**CONFIG, system_prompt=PROMPTS["business"],
                              business_client=business or RecordingBusiness(), tool_trace=trace)

    def respond_with(self, requests, calls, final="查询服务返回了演示结果。"):
        def respond(request):
            payload = json.loads(request.content)
            requests.append(payload)
            if payload["stream"]:
                return httpx.Response(200, content=sse(final))
            return httpx.Response(200, json=plan(calls))
        return respond

    def test_trade_and_logistics_http_results_enter_final_model_context(self):
        business_requests, model_requests, trace = [], [], []
        trade = {"order_no": "A100", "status": "SHIPPED", "status_name": "已发货",
                 "queried_at": "2026-09-25T10:00:00+00:00", "mock": True}
        logistics = {"logistics_no": "L100", "order_no": "A100", "status": "IN_TRANSIT",
                     "status_name": "运输中", "queried_at": "2026-09-25T10:00:01+00:00", "mock": True}

        def business_response(request):
            business_requests.append(request)
            return httpx.Response(200, json=trade if request.url.host == "trade.example" else logistics)

        business = BusinessAPIClient(trade_base_url="https://trade.example",
                                     logistics_base_url="https://logistics.example", timeout=2,
                                     transport=httpx.MockTransport(business_response))
        calls = [tool_call(), tool_call("query_logistics_status",
                                       {"logistics_no": "L100", "order_no": "A100"}, "call_logistics")]
        expected = "演示查询显示：订单已发货，物流运输中。"
        history = [{"role": "user", "content": "订单 A100，物流 L100，请查询两个状态。"}]
        before = copy.deepcopy(history)
        with self.model_transport(self.respond_with(model_requests, calls, expected)):
            answer = self.collect(self.client(business, trace), history)
        self.assertEqual(answer, expected)
        self.assertEqual(history, before)
        self.assertEqual([(r.method, r.url.host, r.url.path) for r in business_requests], [
            ("GET", "trade.example", "/api/orders/status"),
            ("GET", "logistics.example", "/api/logistics/status")])
        self.assertEqual(dict(business_requests[0].url.params), {"order_no": "A100"})
        self.assertEqual(dict(business_requests[1].url.params), {"logistics_no": "L100", "order_no": "A100"})
        for request in business_requests:
            self.assertNotIn("authorization", request.headers)
        self.assertEqual(len(model_requests), 2)
        self.assertFalse(model_requests[0]["stream"])
        self.assertTrue(model_requests[1]["stream"])
        self.assertEqual(model_requests[1]["tool_choice"], "none")
        final_messages = model_requests[1]["messages"]
        self.assertEqual(final_messages[:2], model_requests[0]["messages"])
        self.assertEqual(final_messages[2]["role"], "assistant")
        self.assertEqual(final_messages[2]["tool_calls"], calls)
        self.assertEqual([m["tool_call_id"] for m in final_messages[3:]], ["call_order", "call_logistics"])
        self.assertEqual([m["role"] for m in final_messages[3:]], ["tool", "tool"])
        facts = [json.loads(m["content"]) for m in final_messages[3:]]
        self.assertEqual(facts, [{"ok": True, "source": "trade-system", "data": trade},
                                 {"ok": True, "source": "logistics-system", "data": logistics}])
        self.assertEqual([entry["result"] for entry in trace], facts)

    def test_missing_tracking_number_returns_model_question_without_business_query(self):
        business, requests = RecordingBusiness(), []
        question = "请提供物流单号，才能查询物流状态。"

        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json=plan(text=question))

        with self.model_transport(respond):
            answer = self.collect(self.client(business), [{"role": "user", "content": "订单 A100 的物流怎样了？"}])
        self.assertEqual(answer, question)
        self.assertEqual(business.calls, [])
        self.assertEqual(len(requests), 1)

    def test_query_error_enters_tool_context_for_model_to_explain(self):
        error = {"ok": False, "source": "trade-system", "error": {
            "code": "timeout", "message": "查询服务响应超时，本次未能确认状态。"}}
        requests, trace = [], []
        business = RecordingBusiness(error)
        expected = "本次订单查询超时，暂时无法确认状态，请稍后重试。"
        with self.model_transport(self.respond_with(requests, [tool_call()], expected)):
            answer = self.collect(self.client(business, trace), [{"role": "user", "content": "查 A100"}])
        self.assertEqual(answer, expected)
        self.assertEqual(json.loads(requests[-1]["messages"][-1]["content"]), error)
        self.assertEqual(trace[0]["result"], error)

    def test_identifiers_must_be_complete_tokens_from_user_messages(self):
        histories = [
            [{"role": "user", "content": "查订单状态"}],
            [{"role": "user", "content": "请帮我查订单"},
             {"role": "assistant", "content": "您的订单可能是 A100。"},
             {"role": "user", "content": "请查一下"}],
            [{"role": "user", "content": "订单 XA100 或 A1000 或 A100-extra"}],
            [{"role": "user", "content": "订单 _A100"}],
            [{"role": "user", "content": "订单 -A100"}],
        ]
        for history in histories:
            with self.subTest(history=history):
                requests, business = [], RecordingBusiness()
                with self.model_transport(self.respond_with(requests, [tool_call()])):
                    self.collect(self.client(business), history)
                self.assertEqual(business.calls, [])
                result = json.loads(requests[-1]["messages"][-1]["content"])
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["code"], "unprovided_identifier")

    def test_user_identifier_from_previous_turn_can_be_used(self):
        business, requests = RecordingBusiness(), []
        history = [{"role": "user", "content": "我的订单号：A100。"},
                   {"role": "assistant", "content": "请说明要查询什么。"},
                   {"role": "user", "content": "查询当前订单状态"}]
        with self.model_transport(self.respond_with(requests, [tool_call()])):
            self.collect(self.client(business), history)
        self.assertEqual(business.calls, [("query_order_status", {"order_no": "A100"})])

    def test_unknown_tool_and_invalid_json_never_reach_business_http(self):
        invalid_json = tool_call()
        invalid_json["function"]["arguments"] = "{private invalid json"
        non_object = tool_call()
        non_object["function"]["arguments"] = '["A100"]'
        for call in (tool_call("refund_order"), invalid_json, non_object):
            with self.subTest(call=call):
                requests, business_requests = [], []

                def unexpected_http(request):
                    business_requests.append(request)
                    return httpx.Response(500)

                business = BusinessAPIClient(transport=httpx.MockTransport(unexpected_http))
                with self.model_transport(self.respond_with(requests, [call])):
                    self.collect(self.client(business), [{"role": "user", "content": "查 A100"}])
                self.assertEqual(business_requests, [])
                result = json.loads(requests[-1]["messages"][-1]["content"])
                self.assertFalse(result["ok"])
                self.assertIsInstance(result["error"]["code"], str)
                self.assertIsInstance(result["error"]["message"], str)
                self.assertNotIn("private invalid json", result["error"]["message"])

    def test_client_does_not_reuse_previous_tool_messages(self):
        requests, business = [], RecordingBusiness()
        client = self.client(business)
        history = [{"role": "user", "content": "查询 A100"}]
        original = copy.deepcopy(history)
        with self.model_transport(self.respond_with(requests, [tool_call()])):
            answer = self.collect(client, history)
            self.assertEqual(history, original)
            next_history = [*history, {"role": "assistant", "content": answer},
                            {"role": "user", "content": "再查一次 A100"}]
            next_original = copy.deepcopy(next_history)
            self.collect(client, next_history)
        self.assertEqual(next_history, next_original)
        self.assertEqual(len(requests), 4)
        second_plan = requests[2]["messages"]
        self.assertEqual([m["role"] for m in second_plan], ["system", "user", "assistant", "user"])
        self.assertFalse(any("tool_calls" in message for message in second_plan))
        self.assertEqual(len(business.calls), 2)

    def test_final_stream_cannot_call_tools_or_silently_truncate(self):
        for final in (sse("部分回答", done=False), sse(delta={"tool_calls": [tool_call()]})):
            with self.subTest(final=final):
                requests = []

                def respond(request):
                    payload = json.loads(request.content)
                    requests.append(payload)
                    return (httpx.Response(200, content=final) if payload["stream"]
                            else httpx.Response(200, json=plan([tool_call()])))

                with self.model_transport(respond), self.assertRaises(QwenLLMError):
                    self.collect(self.client(), [{"role": "user", "content": "查 A100"}])
                self.assertEqual(len(requests), 2)

    def test_malformed_planning_responses_do_not_call_business(self):
        cases = [None, {}, {"choices": []}, {"choices": [None]},
                 plan(text=""), plan(text=42),
                 {"choices": [{"message": {"role": "user", "content": "private"}, "finish_reason": "stop"}]},
                 {"choices": [{"message": {"role": "assistant", "content": "partial"}, "finish_reason": "length"}]},
                 plan([tool_call(call_id="same"), tool_call(call_id="same")]),
                 plan([tool_call(call_id=f"call_{i}") for i in range(9)]),
                 plan([{"id": "call_order", "type": "function"}]),
                 plan([tool_call(call_id="")]),
                 plan([{"id": "call_order", "type": "other", "function": {
                     "name": "query_order_status", "arguments": '{"order_no":"A100"}'}}])]
        for body in cases:
            with self.subTest(body=body):
                business = RecordingBusiness()
                with self.model_transport(lambda request: httpx.Response(200, json=body)):
                    with self.assertRaises(QwenLLMError):
                        self.collect(self.client(business), [{"role": "user", "content": "查 A100"}])
                self.assertEqual(business.calls, [])


if __name__ == "__main__":
    unittest.main()
