from __future__ import annotations

import base64
import json
import threading
import uuid
from collections.abc import Callable
from typing import Any

try:
    import websocket
except ImportError:  # Optional until the network client is started.
    websocket = None  # type: ignore[assignment]

from voice_agent_demo.config import Settings


class QwenTtsRealtimeClient:
    """Qwen-TTS-Realtime client; it only accepts text and emits PCM chunks."""

    def __init__(
        self,
        settings: Settings,
        on_audio: Callable[[bytes], None],
        on_error: Callable[[Exception | str], None] | None = None,
    ) -> None:
        self.settings = settings
        self.on_audio = on_audio
        self.on_error = on_error or (lambda _error: None)
        self._ws: websocket.WebSocket | None = None
        self._stop = threading.Event()
        self._response_done = threading.Event()
        self._response_done.set()
        self._receiver: threading.Thread | None = None

    def start(self) -> None:
        if websocket is None:
            raise RuntimeError("缺少 websocket-client，请先 pip install -r requirements.txt。")
        self._ws = websocket.create_connection(
            self.settings.tts_url,
            header=[
                f"Authorization: Bearer {self.settings.api_key}",
                f"X-DashScope-WorkSpace: {self.settings.workspace_id}",
                "User-Agent: voice-agent-demo/0.1",
            ],
            timeout=30,
        )
        self._ws.settimeout(None)
        self._send(
            {
                "event_id": str(uuid.uuid4()),
                "type": "session.update",
                "session": {
                    "voice": self.settings.tts_voice,
                    "mode": "commit",
                    "language_type": self.settings.language_type,
                    "response_format": "pcm",
                    "sample_rate": self.settings.tts_sample_rate,
                },
            }
        )
        self._receiver = threading.Thread(target=self._receive_loop, daemon=True)
        self._receiver.start()

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        # Commit 模式一次只提交一个句子，避免并发 response 导致服务端拒绝请求。
        if not self._response_done.wait(timeout=120):
            raise TimeoutError("TTS 上一段音频在 120 秒内未完成。")
        self._response_done.clear()
        self._send(
            {
                "event_id": str(uuid.uuid4()),
                "type": "input_text_buffer.append",
                "text": text,
            }
        )
        self._send(
            {
                "event_id": str(uuid.uuid4()),
                "type": "input_text_buffer.commit",
            }
        )

    def clear(self) -> None:
        self._send(
            {
                "event_id": str(uuid.uuid4()),
                "type": "input_text_buffer.clear",
            }
        )

    def close(self) -> None:
        self._stop.set()
        if self._ws is not None:
            try:
                self._send({"event_id": str(uuid.uuid4()), "type": "session.finish"})
            except Exception:
                pass
            self._ws.close()
        if self._receiver is not None:
            self._receiver.join(timeout=2)

    def _send(self, event: dict[str, Any]) -> None:
        if self._ws is None:
            raise RuntimeError("TTS WebSocket 未连接。")
        self._ws.send(json.dumps(event, ensure_ascii=False))

    def _receive_loop(self) -> None:
        assert self._ws is not None
        try:
            while not self._stop.is_set():
                raw = self._ws.recv()
                if not raw:
                    continue
                event = json.loads(raw)
                event_type = event.get("type")
                if event_type == "response.audio.delta":
                    self.on_audio(base64.b64decode(event["delta"]))
                elif event_type == "response.audio.done":
                    self._response_done.set()
                elif event_type == "error":
                    self._response_done.set()
                    self.on_error(event)
        except Exception as exc:
            if not self._stop.is_set():
                self.on_error(exc)
