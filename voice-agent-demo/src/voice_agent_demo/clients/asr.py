from __future__ import annotations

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


class FunAsrRealtimeClient:
    """Fun-ASR realtime client. It only converts PCM frames into text events."""

    def __init__(
        self,
        settings: Settings,
        on_partial: Callable[[str], None] | None = None,
        on_final: Callable[[str], None] | None = None,
        on_error: Callable[[Exception | str], None] | None = None,
    ) -> None:
        self.settings = settings
        self.on_partial = on_partial or (lambda _text: None)
        self.on_final = on_final or (lambda _text: None)
        self.on_error = on_error or (lambda _error: None)
        self._ws: websocket.WebSocket | None = None
        self._task_id = str(uuid.uuid4())
        self._started = threading.Event()
        self._stop = threading.Event()
        self._receiver: threading.Thread | None = None

    def start(self) -> None:
        if websocket is None:
            raise RuntimeError("缺少 websocket-client，请先 pip install -r requirements.txt。")
        self._ws = websocket.create_connection(
            self.settings.asr_url,
            header=[
                f"Authorization: Bearer {self.settings.api_key}",
                f"X-DashScope-WorkSpace: {self.settings.workspace_id}",
                "User-Agent: voice-agent-demo/0.1",
            ],
            timeout=30,
        )
        self._ws.settimeout(None)
        self._send_json(
            {
                "header": {
                    "action": "run-task",
                    "task_id": self._task_id,
                    "streaming": "duplex",
                },
                "payload": {
                    "task_group": "audio",
                    "task": "asr",
                    "function": "recognition",
                    "model": self.settings.asr_model,
                    "parameters": {
                        "format": "pcm",
                        "sample_rate": self.settings.asr_sample_rate,
                    },
                    "input": {},
                },
            }
        )
        self._receiver = threading.Thread(target=self._receive_loop, daemon=True)
        self._receiver.start()
        if not self._started.wait(timeout=15):
            raise TimeoutError("ASR 未在 15 秒内返回 task-started。")

    def send_audio(self, pcm16: bytes) -> None:
        if not self._started.wait(timeout=15):
            raise RuntimeError("ASR 任务尚未启动。")
        if self._ws is None:
            raise RuntimeError("ASR WebSocket 未连接。")
        if websocket is None:
            raise RuntimeError("缺少 websocket-client，请先 pip install -r requirements.txt。")
        self._ws.send(pcm16, opcode=websocket.ABNF.OPCODE_BINARY)

    def finish(self) -> None:
        if self._ws is not None:
            self._send_json(
                {
                    "header": {
                        "action": "finish-task",
                        "task_id": self._task_id,
                        "streaming": "duplex",
                    },
                    "payload": {"input": {}},
                }
            )

    def close(self) -> None:
        self._stop.set()
        if self._ws is not None:
            self._ws.close()
        if self._receiver is not None:
            self._receiver.join(timeout=2)

    def _send_json(self, payload: dict[str, Any]) -> None:
        if self._ws is None:
            raise RuntimeError("ASR WebSocket 未连接。")
        self._ws.send(json.dumps(payload, ensure_ascii=False))

    def _receive_loop(self) -> None:
        assert self._ws is not None
        try:
            while not self._stop.is_set():
                raw = self._ws.recv()
                if not raw:
                    continue
                event = json.loads(raw)
                header = event.get("header", {})
                event_name = header.get("event")
                if event_name == "task-started":
                    self._started.set()
                elif event_name == "result-generated":
                    sentence = event.get("payload", {}).get("output", {}).get("sentence", {})
                    text = sentence.get("text", "")
                    if not text or sentence.get("heartbeat"):
                        continue
                    if sentence.get("sentence_end"):
                        self.on_final(text)
                    else:
                        self.on_partial(text)
                elif event_name == "task-failed":
                    self.on_error(f"ASR task-failed: {header.get('error_message', '')}")
                    return
        except Exception as exc:  # WebSocket close is also reported to the orchestrator.
            if not self._stop.is_set():
                self.on_error(exc)
