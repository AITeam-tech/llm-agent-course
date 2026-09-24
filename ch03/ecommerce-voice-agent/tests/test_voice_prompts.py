"""验证新增提示使用现有语音/文本入口，并保证清空后的对话状态。"""
from __future__ import annotations

import asyncio
import importlib
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from aliyun_speech import MockASR, MockTTS
from prompts import PROMPTS

# 离线测试不读取用户的真实本机配置。
with patch("dotenv.load_dotenv"):
    server = importlib.import_module("server")


class RecordingLLM:
    def __init__(self, pending=False):
        self.calls = []
        self.pending = pending

    async def stream_reply(self, messages):
        self.calls.append([dict(m) for m in messages])
        if self.pending and len(self.calls) == 1:
            await asyncio.Event().wait()
        yield "请描述您需要的帮助。"


def receive_until(ws, event_type):
    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["type"] == event_type:
            return events


class VoicePromptTests(unittest.TestCase):
    def test_both_real_provider_paths_use_selected_prompt(self):
        for version in PROMPTS:
            for use_bailian in (False, True):
                settings = {"DEMO_MODE": "false", "PROMPT_VERSION": version,
                            "SYSTEM_PROMPT": "旧版通用助手不应覆盖版本", "DASHSCOPE_API_KEY": "unit-test-key",
                            "ALIYUN_ACCESS_KEY_ID": "test-id", "ALIYUN_ACCESS_KEY_SECRET": "test-secret",
                            "NLS_APP_KEY": "test-app", "QWEN_MODEL": "test-model"}
                if use_bailian:
                    settings["DASHSCOPE_WORKSPACE_ID"] = "test-workspace"
                with self.subTest(version=version, bailian=use_bailian), patch.dict(os.environ, settings, clear=True):
                    # 与 WebSocket 运行方式一致，NLS 的锁在事件循环内创建。
                    async def build():
                        return server.build_services()
                    _, llm, _, _ = asyncio.run(build())
                    self.assertEqual(llm.system_prompt, PROMPTS[version])
                    self.assertEqual(llm.model, "test-model")

    def test_text_turns_reuse_history_and_clear_starts_fresh(self):
        llm = RecordingLLM()
        with patch("server.build_services", return_value=(MockASR(), llm, MockTTS(), "demo")), TestClient(server.app) as client:
            with client.websocket_connect("/ws") as ws:
                self.assertEqual(ws.receive_json()["type"], "ready")
                for text in ("我要退款。", "A100，还没发货。"):
                    ws.send_json({"type": "text", "text": text})
                    events = receive_until(ws, "assistant.done")
                    self.assertEqual(events[-1]["mode"], "text")
                ws.send_json({"type": "clear"})
                receive_until(ws, "cleared")
                ws.send_json({"type": "text", "text": "我要投诉。"})
                receive_until(ws, "assistant.done")
        self.assertEqual([len(m) for m in llm.calls], [1, 3, 1])
        self.assertEqual(llm.calls[1][0]["content"], "我要退款。")

    def test_clear_cancels_inflight_reply_without_restoring_old_history(self):
        llm = RecordingLLM(pending=True)
        with patch("server.build_services", return_value=(MockASR(), llm, MockTTS(), "demo")), TestClient(server.app) as client:
            with client.websocket_connect("/ws") as ws:
                ws.receive_json()
                ws.send_json({"type": "text", "text": "旧问题"})
                receive_until(ws, "asr.final")
                ws.send_json({"type": "clear"})
                events = receive_until(ws, "cleared")
                self.assertIn("turn.cancelled", [e["type"] for e in events])
                ws.send_json({"type": "text", "text": "新问题"})
                receive_until(ws, "assistant.done")
        self.assertEqual(llm.calls[-1], [{"role": "user", "content": "新问题"}])


if __name__ == "__main__":
    unittest.main()
