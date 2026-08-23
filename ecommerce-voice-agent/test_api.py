"""Local smoke test for the MVP providers and FastAPI routes."""

import asyncio
import os
import struct
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from aliyun_speech import MockASR, MockTTS, NLSConfig, NLSCredential
from bailian_speech import BailianASR, BailianTTS
from qwen_llm import MockLLM
from server import app, build_services


async def test_mock_turn() -> None:
    pcm = struct.pack("<" + "h" * 1600, *([0] * 1600))
    transcript = await MockASR().transcribe(pcm)
    assert "演示语音" in transcript

    parts = []
    async for token in MockLLM().stream_reply([{"role": "user", "content": transcript}]):
        parts.append(token)
    answer = "".join(parts)
    assert answer and transcript in answer
    audio = await MockTTS().synthesize(answer)
    assert audio and len(audio[0]) > 100

    credential = NLSCredential(NLSConfig("app", "id", "secret"))
    calls = []
    credential._create_token = lambda: calls.append(True) or {
        "Token": {"Id": "signed-token", "ExpireTime": int(time.time()) + 3600}
    }
    assert await credential.token() == "signed-token"
    assert await credential.token() == "signed-token"
    assert len(calls) == 1


def test_http_and_websocket() -> None:
    os.environ["DEMO_MODE"] = "true"
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/health").json() == {"status": "ok", "mode": "demo"}
        with client.websocket_connect("/ws") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            assert ready["voice"] == "siyue"
            assert {option["id"] for option in ready["voice_options"]} >= {"siyue", "sicheng"}
            ws.send_json({"type": "voice.update", "voice": "sicheng"})
            assert ws.receive_json() == {"type": "voice.updated", "voice": "sicheng"}
            ws.send_json({"type": "start"})
            ws.receive_json()
            ws.send_bytes(b"\x00\x00" * 800)
            ws.send_json({"type": "commit"})
            events = []
            while True:
                event = ws.receive()
                if event.get("bytes") is not None:
                    assert len(event["bytes"]) > 100
                    continue
                payload = event.get("text")
                if payload:
                    message_type = __import__("json").loads(payload)["type"]
                    events.append(message_type)
                    if message_type == "assistant.done":
                        break
            assert "asr.final" in events
            assert "assistant.delta" in events

            # Demo browser ASR can pass a real SpeechRecognition transcript
            # while keeping the voice response mode and mock TTS bytes.
            browser_transcript = "我想查询订单物流"
            ws.send_json({"type": "start"})
            ws.receive_json()
            ws.send_bytes(b"\x00\x00" * 800)
            ws.send_json({"type": "commit", "transcript": browser_transcript})
            browser_events = []
            browser_audio = False
            browser_final = None
            while True:
                event = ws.receive()
                if event.get("bytes") is not None:
                    browser_audio = True
                    continue
                payload = event.get("text")
                if payload:
                    message = __import__("json").loads(payload)
                    browser_events.append(message["type"])
                    if message["type"] == "asr.final":
                        browser_final = message
                    if message["type"] == "assistant.done":
                        break
            assert browser_final and browser_final["text"] == browser_transcript
            assert browser_final["source"] == "browser-asr"
            assert "assistant.text" in browser_events
            assert browser_audio

            # Text input exercises the browser fallback while preserving the
            # text-only response path without emitting TTS audio.
            ws.send_json({"type": "text", "text": "请介绍一下退费政策"})
            text_events = []
            text_audio = False
            while True:
                event = ws.receive()
                if event.get("bytes") is not None:
                    text_audio = True
                    continue
                payload = event.get("text")
                if payload:
                    message = __import__("json").loads(payload)
                    text_events.append(message["type"])
                    if message["type"] == "assistant.done":
                        break
            assert "asr.final" in text_events
            assert "assistant.text" in text_events
            assert not text_audio

    asyncio.run(test_mock_turn())


def test_bailian_service_selection_without_network() -> None:
    previous = {
        key: os.environ.get(key)
        for key in ("DEMO_MODE", "DASHSCOPE_API_KEY", "DASHSCOPE_WORKSPACE_ID")
    }
    try:
        os.environ["DEMO_MODE"] = "false"
        os.environ["DASHSCOPE_API_KEY"] = "test-key"
        os.environ["DASHSCOPE_WORKSPACE_ID"] = "test-workspace"
        asr, _llm, tts, provider = build_services()
        assert provider == "aliyun-bailian"
        assert isinstance(asr, BailianASR)
        assert isinstance(tts, BailianTTS)
        assert _llm.workspace_id == "test-workspace"
        assert _llm.base_url == (
            "https://test-workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
        )
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_system_prompt_file() -> None:
    from server import _system_prompt

    assert "电商智能客服语音机器人" in _system_prompt()
    assert "订单号" in _system_prompt()


if __name__ == "__main__":
    test_http_and_websocket()
    test_bailian_service_selection_without_network()
    print("smoke tests passed")
