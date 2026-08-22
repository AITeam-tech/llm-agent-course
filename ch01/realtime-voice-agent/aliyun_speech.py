"""Small async adapters for Alibaba Cloud NLS ASR and TTS."""

from __future__ import annotations

import asyncio
import json
import math
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

from aliyunsdkcore.client import AcsClient
from aliyunsdkcore.request import CommonRequest
import websockets


class AliyunSpeechError(RuntimeError):
    """Raised when an NLS request cannot be completed."""


TTS_VOICE_OPTIONS: tuple[dict[str, str], ...] = (
    {"id": "siyue", "label": "思悦", "description": "温柔女声"},
    {"id": "sicheng", "label": "思诚", "description": "沉稳男声"},
    {"id": "sijia", "label": "思佳", "description": "清晰女声"},
)


@dataclass(frozen=True)
class NLSConfig:
    app_key: str
    access_key_id: str
    access_key_secret: str
    region_id: str = "cn-shanghai"
    gateway_url: str = "wss://nls-gateway-cn-shanghai.aliyuncs.com/ws/v1"
    token_domain: str = "nls-meta.cn-shanghai.aliyuncs.com"
    tts_voice: str = "siyue"
    tts_sample_rate: int = 24000


class NLSCredential:
    """Fetch and cache the short-lived NLS token."""

    def __init__(self, config: NLSConfig) -> None:
        self.config = config
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def token(self) -> str:
        if self._token and time.time() < self._expires_at:
            return self._token
        async with self._lock:
            if self._token and time.time() < self._expires_at:
                return self._token
            body = await asyncio.to_thread(self._create_token)
            token = body.get("Token", {}).get("Id")
            if not token:
                raise AliyunSpeechError(f"NLS token response did not contain Token.Id: {body}")
            self._token = token
            provider_expiry = float(body.get("Token", {}).get("ExpireTime") or 0)
            self._expires_at = provider_expiry - 300 if provider_expiry else time.time() + 23 * 60 * 60
            return token

    def _create_token(self) -> dict[str, Any]:
        client = AcsClient(
            self.config.access_key_id,
            self.config.access_key_secret,
            self.config.region_id,
        )
        request = CommonRequest()
        request.set_method("POST")
        request.set_domain(self.config.token_domain)
        request.set_version("2019-02-28")
        request.set_action_name("CreateToken")
        response = client.do_action_with_exception(request)
        return json.loads(response.decode("utf-8"))


def _header(name: str, task_id: str, app_key: str) -> dict[str, str]:
    return {
        "message_id": uuid.uuid4().hex,
        "task_id": task_id,
        "namespace": "SpeechRecognizer" if name.endswith("Recognition") else "SpeechSynthesizer",
        "name": name,
        "appkey": app_key,
    }


class AliyunASR:
    def __init__(self, config: NLSConfig, credential: NLSCredential) -> None:
        self.config = config
        self.credential = credential

    async def transcribe(self, pcm: bytes) -> str:
        if not pcm:
            return ""
        token = await self.credential.token()
        task_id = uuid.uuid4().hex
        url = f"{self.config.gateway_url}?token={token}"
        try:
            async with websockets.connect(url, ping_interval=None, max_size=None) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "header": _header("StartRecognition", task_id, self.config.app_key),
                            "payload": {
                                "format": "pcm",
                                "sample_rate": 16000,
                                "enable_intermediate_result": False,
                                "enable_punctuation_prediction": True,
                                "enable_inverse_text_normalization": True,
                            },
                        }
                    )
                )
                await self._wait_for_started(ws, "RecognitionStarted")
                await ws.send(pcm)
                await ws.send(
                    json.dumps(
                        {"header": _header("StopRecognition", task_id, self.config.app_key)}
                    )
                )

                result = ""
                async for message in ws:
                    if isinstance(message, bytes):
                        continue
                    event = json.loads(message)
                    header = event.get("header", {})
                    name = header.get("name")
                    payload = event.get("payload", {}) or {}
                    if name in {"RecognitionResultChanged", "RecognitionCompleted"}:
                        result = payload.get("result") or result
                    if name in {"TaskFailed", "RecognitionTaskFailed"}:
                        raise AliyunSpeechError(payload.get("status_text") or str(event))
                    if name == "RecognitionCompleted":
                        return result.strip()
                return result.strip()
        except (websockets.WebSocketException, OSError) as exc:
            raise AliyunSpeechError(f"ASR websocket failed: {exc}") from exc

    @staticmethod
    async def _wait_for_started(ws: Any, started_name: str) -> None:
        try:
            while True:
                message = await asyncio.wait_for(ws.recv(), timeout=15)
                if isinstance(message, bytes):
                    continue
                event = json.loads(message)
                header = event.get("header", {})
                name = header.get("name")
                if name == started_name:
                    return
                if name in {"TaskFailed", "RecognitionTaskFailed"}:
                    payload = event.get("payload", {}) or {}
                    raise AliyunSpeechError(payload.get("status_text") or str(event))
        except asyncio.TimeoutError as exc:
            raise AliyunSpeechError(f"NLS did not send {started_name}") from exc


class AliyunTTS:
    def __init__(self, config: NLSConfig, credential: NLSCredential) -> None:
        self.config = config
        self.credential = credential

    async def synthesize(self, text: str, *, voice: str | None = None) -> list[bytes]:
        if not text.strip():
            return []
        token = await self.credential.token()
        task_id = uuid.uuid4().hex
        url = f"{self.config.gateway_url}?token={token}"
        chunks: list[bytes] = []
        try:
            async with websockets.connect(url, ping_interval=None, max_size=None) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "header": _header("StartSynthesis", task_id, self.config.app_key),
                            "payload": {
                                "voice": voice or self.config.tts_voice,
                                "format": "pcm",
                                "sample_rate": self.config.tts_sample_rate,
                                "volume": 50,
                                "speech_rate": 0,
                                "pitch_rate": 0,
                            },
                        }
                    )
                )
                await AliyunASR._wait_for_started(ws, "SynthesisStarted")
                await ws.send(
                    json.dumps(
                        {
                            "header": _header("SendText", task_id, self.config.app_key),
                            "payload": {"text": text},
                        }
                    )
                )
                await ws.send(
                    json.dumps(
                        {"header": _header("StopSynthesis", task_id, self.config.app_key)}
                    )
                )

                async for message in ws:
                    if isinstance(message, bytes):
                        chunks.append(message)
                        continue
                    event = json.loads(message)
                    header = event.get("header", {})
                    name = header.get("name")
                    if name in {"TaskFailed", "SynthesisTaskFailed"}:
                        payload = event.get("payload", {}) or {}
                        raise AliyunSpeechError(payload.get("status_text") or str(event))
                    if name == "SynthesisCompleted":
                        break
            return chunks
        except (websockets.WebSocketException, OSError) as exc:
            raise AliyunSpeechError(f"TTS websocket failed: {exc}") from exc


class MockASR:
    async def transcribe(self, pcm: bytes) -> str:
        await asyncio.sleep(0.15)
        seconds = len(pcm) / (16000 * 2)
        return f"这是一段 {seconds:.1f} 秒的演示语音"


class MockTTS:
    """Generate a short audible tone so the local demo has a real audio loop."""

    async def synthesize(self, text: str, *, voice: str | None = None) -> list[bytes]:
        await asyncio.sleep(0.15)
        sample_rate = 24000
        duration = min(1.2, max(0.35, len(text) * 0.018))
        samples = int(sample_rate * duration)
        frequencies = {"siyue": 520, "sicheng": 390, "sijia": 650}
        frequency = frequencies.get(voice or "siyue", 520)
        pcm = bytearray()
        for index in range(samples):
            envelope = min(1.0, index / 500) * min(1.0, (samples - index) / 1500)
            value = int(9000 * envelope * math.sin(2 * math.pi * frequency * index / sample_rate))
            pcm.extend(value.to_bytes(2, "little", signed=True))
        return [bytes(pcm)]


def nls_config_from_env() -> NLSConfig:
    return NLSConfig(
        app_key=os.getenv("NLS_APP_KEY", ""),
        access_key_id=os.getenv("ALIYUN_ACCESS_KEY_ID", ""),
        access_key_secret=os.getenv("ALIYUN_ACCESS_KEY_SECRET", ""),
        region_id=os.getenv("NLS_REGION_ID", "cn-shanghai"),
        gateway_url=os.getenv(
            "NLS_GATEWAY_URL", "wss://nls-gateway-cn-shanghai.aliyuncs.com/ws/v1"
        ),
        token_domain=os.getenv(
            "NLS_TOKEN_DOMAIN", "nls-meta.cn-shanghai.aliyuncs.com"
        ),
        tts_voice=os.getenv("NLS_TTS_VOICE", os.getenv("TTS_VOICE", "siyue")),
        tts_sample_rate=int(os.getenv("TTS_SAMPLE_RATE", "24000")),
    )
