"""Blocking adapters for Bailian Fun-ASR and Qwen-TTS realtime APIs.

The Chapter 1 page uses an async FastAPI WebSocket, so these small clients run
in worker threads via ``asyncio.to_thread``. They intentionally keep ASR and
TTS separate from the Qwen Chat Completions client.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import uuid
from dataclasses import dataclass
from typing import Any

try:
    import websocket
except ImportError:  # pragma: no cover - dependency is installed by requirements.txt
    websocket = None  # type: ignore[assignment]


class BailianSpeechError(RuntimeError):
    """Raised when a Bailian realtime speech request fails."""


@dataclass(frozen=True)
class BailianConfig:
    api_key: str
    workspace_id: str
    asr_model: str = "qwen-audio-3.0-asr-flash-streaming"
    tts_model: str = "qwen3-tts-flash-realtime"
    tts_voice: str = "Cherry"
    asr_sample_rate: int = 16_000
    tts_sample_rate: int = 24_000
    language_type: str = "Chinese"

    @property
    def asr_url(self) -> str:
        return f"wss://{self.workspace_id}.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference"

    @property
    def tts_url(self) -> str:
        return f"wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model={self.tts_model}"


def bailian_config_from_env() -> BailianConfig | None:
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    if not api_key or api_key == "sk-replace-me" or not workspace_id:
        return None
    return BailianConfig(
        api_key=api_key,
        workspace_id=workspace_id,
        asr_model=os.getenv("ASR_MODEL", "qwen-audio-3.0-asr-flash-streaming"),
        tts_model=os.getenv("TTS_MODEL", "qwen3-tts-flash-realtime"),
        tts_voice=os.getenv("TTS_VOICE", "Cherry"),
        asr_sample_rate=int(os.getenv("ASR_SAMPLE_RATE", "16000")),
        tts_sample_rate=int(os.getenv("TTS_SAMPLE_RATE", "24000")),
        language_type=os.getenv("LANGUAGE_TYPE", "Chinese"),
    )


class BailianASR:
    """Send one PCM utterance to Fun-ASR and return its final transcript."""

    def __init__(self, config: BailianConfig) -> None:
        self.config = config

    def transcribe(self, pcm: bytes) -> str:
        if not pcm:
            return ""
        if websocket is None:
            raise BailianSpeechError("缺少 websocket-client，请先安装项目依赖")
        task_id = str(uuid.uuid4())
        ws = None
        try:
            ws = websocket.create_connection(
                self.config.asr_url,
                header=[
                    f"Authorization: Bearer {self.config.api_key}",
                    f"X-DashScope-WorkSpace: {self.config.workspace_id}",
                    "User-Agent: ch01-realtime-voice-agent/1.0",
                ],
                timeout=30,
            )
            ws.settimeout(30)
            ws.send(
                json.dumps(
                    {
                        "header": {"action": "run-task", "task_id": task_id, "streaming": "duplex"},
                        "payload": {
                            "task_group": "audio",
                            "task": "asr",
                            "function": "recognition",
                            "model": self.config.asr_model,
                            "parameters": {
                                "format": "pcm",
                                "sample_rate": self.config.asr_sample_rate,
                            },
                            "input": {},
                        },
                    },
                    ensure_ascii=False,
                )
            )
            self._wait_for_event(ws, "task-started")
            ws.send(pcm, opcode=websocket.ABNF.OPCODE_BINARY)
            ws.send(
                json.dumps(
                    {
                        "header": {
                            "action": "finish-task",
                            "task_id": task_id,
                            "streaming": "duplex",
                        },
                        "payload": {"input": {}},
                    }
                )
            )
            result = ""
            while True:
                raw = ws.recv()
                if not raw:
                    continue
                event = json.loads(raw)
                header = event.get("header", {})
                name = header.get("event")
                if name == "result-generated":
                    sentence = event.get("payload", {}).get("output", {}).get("sentence", {})
                    text = str(sentence.get("text", "")).strip()
                    if text and not sentence.get("heartbeat"):
                        result = text
                    if sentence.get("sentence_end"):
                        return result
                elif name == "task-failed":
                    raise BailianSpeechError(header.get("error_message", "ASR task-failed"))
                elif name in {"task-finished", "task-stopped"}:
                    return result
        except BailianSpeechError:
            raise
        except Exception as exc:
            raise BailianSpeechError(f"Fun-ASR 请求失败: {exc}") from exc
        finally:
            if ws is not None:
                ws.close()

    @staticmethod
    def _wait_for_event(ws: Any, event_name: str) -> None:
        while True:
            raw = ws.recv()
            if not raw:
                continue
            event = json.loads(raw)
            header = event.get("header", {})
            name = header.get("event")
            if name == event_name:
                return
            if name == "task-failed":
                raise BailianSpeechError(header.get("error_message", "ASR task-failed"))


class BailianTTS:
    """Synthesize one answer and return raw 24 kHz PCM chunks."""

    def __init__(self, config: BailianConfig) -> None:
        self.config = config

    def synthesize(self, text: str, *, voice: str | None = None) -> list[bytes]:
        if not text.strip():
            return []
        if websocket is None:
            raise BailianSpeechError("缺少 websocket-client，请先安装项目依赖")
        ws = None
        response_done = threading.Event()
        chunks: list[bytes] = []
        try:
            ws = websocket.create_connection(
                self.config.tts_url,
                header=[
                    f"Authorization: Bearer {self.config.api_key}",
                    f"X-DashScope-WorkSpace: {self.config.workspace_id}",
                    "User-Agent: ch01-realtime-voice-agent/1.0",
                ],
                timeout=30,
            )
            ws.settimeout(30)
            voice_map = {
                "siyue": self.config.tts_voice,
                "sicheng": "Ethan",
                "sijia": "Chelsie",
            }
            ws.send(
                json.dumps(
                    {
                        "event_id": str(uuid.uuid4()),
                        "type": "session.update",
                        "session": {
                            "voice": voice_map.get(voice or "", voice or self.config.tts_voice),
                            "mode": "commit",
                            "language_type": self.config.language_type,
                            "response_format": "pcm",
                            "sample_rate": self.config.tts_sample_rate,
                        },
                    },
                    ensure_ascii=False,
                )
            )
            ws.send(json.dumps({"event_id": str(uuid.uuid4()), "type": "input_text_buffer.append", "text": text}, ensure_ascii=False))
            ws.send(json.dumps({"event_id": str(uuid.uuid4()), "type": "input_text_buffer.commit"}))
            while not response_done.is_set():
                raw = ws.recv()
                if not raw:
                    continue
                event = json.loads(raw)
                event_type = event.get("type")
                if event_type == "response.audio.delta":
                    chunks.append(base64.b64decode(event.get("delta", "")))
                elif event_type == "response.audio.done":
                    response_done.set()
                elif event_type == "error":
                    raise BailianSpeechError(str(event))
            return chunks
        except BailianSpeechError:
            raise
        except Exception as exc:
            raise BailianSpeechError(f"Qwen-TTS 请求失败: {exc}") from exc
        finally:
            if ws is not None:
                ws.close()
