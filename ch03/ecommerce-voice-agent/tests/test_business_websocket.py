"""离线验收真实工具编排经过 WebSocket；固定模型响应不代表真实模型效果。"""
from __future__ import annotations

import copy
import importlib
import json
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from prompts import PROMPTS
from qwen_llm import QwenChatClient

with patch("dotenv.load_dotenv"):
    server = importlib.import_module("server")


REAL_ASYNC_CLIENT = httpx.AsyncClient
CONFIG = {"api_key": "unit-test-key", "model": "test-model",
          "base_url": "https://model.example/v1", "temperature": 0.4, "timeout": 2.0}


def query_call(name="query_order_status", **arguments):
    return {"id": "call_status", "type": "function", "function": {
        "name": name, "arguments": json.dumps(arguments)}}


class RecordingBusiness:
    def __init__(self):
        self.calls = []

    async def execute(self, name, arguments):
        self.calls.append((name, copy.deepcopy(arguments)))
        logistics = name == "query_logistics_status"
        return {"ok": True, "source": "logistics-system" if logistics else "trade-system",
                "data": {**arguments, "status": "IN_TRANSIT" if logistics else "SHIPPED",
                         "status_name": "运输中" if logistics else "已发货",
                         "queried_at": "2026-09-25T10:00:00+00:00", "mock": True}}


class RecordingASR:
    def __init__(self, transcript):
        self.transcript = transcript
        self.calls = []

    async def transcribe(self, pcm):
        self.calls.append(pcm)
        return self.transcript


class RecordingTTS:
    def __init__(self):
        self.calls = []
        self.chunks = [b"\x01\x00" * 100, b"\x02\x00" * 100]

    async def synthesize(self, text, *, voice):
        self.calls.append((text, voice))
        return self.chunks


class SyncRecordingASR(RecordingASR):
    def transcribe(self, pcm):
        self.calls.append(pcm)
        return self.transcript


class SyncRecordingTTS(RecordingTTS):
    def synthesize(self, text, *, voice):
        self.calls.append((text, voice))
        return self.chunks


class ScriptedModel:
    """MockTransport 返回工具规划 JSON，再返回最终 SSE；不替换 QwenChatClient。"""
    def __init__(self, turns):
        self.turns = iter(turns)
        self.active = None
        self.requests = []

    def __call__(self, request):
        payload = json.loads(request.content)
        self.requests.append(payload)
        if not payload["stream"]:
            self.active = next(self.turns)
            call = self.active.get("call")
            message = {"role": "assistant", "content": self.active.get("text")}
            if call:
                message["tool_calls"] = [call]
            return httpx.Response(200, json={"choices": [{"message": message,
                "finish_reason": "tool_calls" if call else "stop"}]})
        answer = self.active["answer"]
        split = len(answer) // 2
        events = [{"choices": [{"delta": {"content": part}}]} for part in (answer[:split], answer[split:])]
        body = "".join("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events)
        return httpx.Response(200, content=(body + "data: [DONE]\n\n").encode())


def receive_until(ws, event_type):
    messages, audio = [], []
    for _ in range(50):
        event = ws.receive()
        if event.get("bytes") is not None:
            audio.append(event["bytes"])
            continue
        if event.get("text") is None:
            raise AssertionError(f"WebSocket 在 {event_type} 前关闭")
        message = json.loads(event["text"])
        messages.append(message)
        if message["type"] == "error":
            raise AssertionError(message)
        if message["type"] == event_type:
            return messages, audio
    raise AssertionError(f"未收到 {event_type}")


class BusinessWebSocketTests(unittest.TestCase):
    def model_transport(self, handler):
        transport = httpx.MockTransport(handler)

        def client(**kwargs):
            kwargs.setdefault("transport", transport)
            return REAL_ASYNC_CLIENT(**kwargs)

        return patch("qwen_llm.httpx.AsyncClient", side_effect=client)

    def make_llm(self, business):
        return QwenChatClient(**CONFIG, system_prompt=PROMPTS["business"], business_client=business)

    def assert_answer(self, messages, answer, mode):
        self.assertEqual(messages[-1]["type"], "assistant.done")
        self.assertEqual(messages[-1]["mode"], mode)
        displayed = [m for m in messages if m["type"] == "assistant.text"]
        self.assertEqual([m["text"] for m in displayed], [answer])
        self.assertEqual(displayed[0]["mode"], mode)
        self.assertEqual("".join(m["text"] for m in messages if m["type"] == "assistant.delta"), answer)

    def test_text_queries_use_tool_results_keep_history_and_clear_without_tts(self):
        answer = "演示查询显示，订单 A100 当前已发货。"
        question = "请提供需要查询的订单号。"
        model = ScriptedModel([
            {"call": query_call(order_no="A100"), "answer": answer},
            {"call": query_call(order_no="A100"), "answer": answer},
            {"text": question},
        ])
        business, asr, tts = RecordingBusiness(), RecordingASR("不应调用语音识别"), RecordingTTS()
        services = (asr, self.make_llm(business), tts, "aliyun")
        with self.model_transport(model), patch("server.build_services", return_value=services), TestClient(server.app) as client:
            with client.websocket_connect("/ws") as ws:
                self.assertEqual(ws.receive_json()["type"], "ready")
                for text in ("查询订单 A100", "请再查询这个订单"):
                    ws.send_json({"type": "text", "text": text})
                    messages, audio = receive_until(ws, "assistant.done")
                    self.assert_answer(messages, answer, "text")
                    self.assertEqual(audio, [])
                    transcript = next(m for m in messages if m["type"] == "asr.final")
                    self.assertEqual((transcript["source"], transcript["text"]), ("text", text))
                ws.send_json({"type": "clear"})
                receive_until(ws, "cleared")
                ws.send_json({"type": "text", "text": "请查询我的订单"})
                messages, audio = receive_until(ws, "assistant.done")
                self.assert_answer(messages, question, "text")
                self.assertEqual(audio, [])
        self.assertEqual(asr.calls, [])
        self.assertEqual(tts.calls, [])
        self.assertEqual(business.calls, [("query_order_status", {"order_no": "A100"})] * 2)
        plans = [r for r in model.requests if not r["stream"]]
        self.assertEqual([len(r["messages"]) for r in plans], [2, 4, 2])
        self.assertEqual(plans[1]["messages"][2], {"role": "assistant", "content": answer})
        self.assertEqual(plans[-1]["messages"][-1], {"role": "user", "content": "请查询我的订单"})
        for request in plans:
            self.assertFalse(any(m["role"] == "tool" or "tool_calls" in m for m in request["messages"]))
        finals = [r for r in model.requests if r["stream"]]
        self.assertEqual(len(finals), 2)
        for request in finals:
            self.assertEqual(request["tool_choice"], "none")
            result = json.loads(request["messages"][-1]["content"])
            self.assertEqual(result["source"], "trade-system")
            self.assertEqual(result["data"]["status_name"], "已发货")
            self.assertTrue(result["data"]["mock"])

    def test_voice_query_sends_tool_grounded_reply_to_tts_for_both_speech_providers(self):
        transcript = "请查询物流单 L100"
        answer = "演示查询显示，物流 L100 当前运输中。"
        pcm = b"\x00\x00" * 800
        for provider in ("aliyun", "aliyun-bailian"):
            with self.subTest(provider=provider):
                model = ScriptedModel([{"call": query_call("query_logistics_status", logistics_no="L100"),
                                        "answer": answer}])
                business = RecordingBusiness()
                asr = (SyncRecordingASR if provider == "aliyun-bailian" else RecordingASR)(transcript)
                tts = (SyncRecordingTTS if provider == "aliyun-bailian" else RecordingTTS)()
                services = (asr, self.make_llm(business), tts, provider)
                with self.model_transport(model), patch("server.build_services", return_value=services), TestClient(server.app) as client:
                    with client.websocket_connect("/ws") as ws:
                        ready = ws.receive_json()
                        self.assertEqual(ready["type"], "ready")
                        ws.send_json({"type": "voice.update", "voice": "sicheng"})
                        self.assertEqual(ws.receive_json()["type"], "voice.updated")
                        ws.send_json({"type": "start"})
                        self.assertEqual(ws.receive_json()["type"], "recording.started")
                        ws.send_bytes(pcm)
                        ws.send_json({"type": "commit"})
                        messages, audio = receive_until(ws, "assistant.done")
                self.assert_answer(messages, answer, "voice")
                asr_event = next(m for m in messages if m["type"] == "asr.final")
                self.assertEqual((asr_event["source"], asr_event["text"]), ("asr", transcript))
                self.assertEqual(asr.calls, [pcm])
                self.assertEqual(tts.calls, [(answer, "sicheng")])
                self.assertEqual(audio, tts.chunks)
                self.assertEqual(business.calls, [("query_logistics_status", {"logistics_no": "L100"})])
                self.assertEqual(len(model.requests), 2)
                final = model.requests[-1]
                self.assertTrue(final["stream"])
                self.assertEqual(final["tool_choice"], "none")
                self.assertEqual(final["messages"][-1]["role"], "tool")
                result = json.loads(final["messages"][-1]["content"])
                self.assertEqual(result["source"], "logistics-system")
                self.assertEqual(result["data"]["status_name"], "运输中")
                self.assertTrue(result["data"]["mock"])


if __name__ == "__main__":
    unittest.main()
