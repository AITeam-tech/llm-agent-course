import json
import base64
import asyncio
import time
import websockets
from typing import Optional, AsyncGenerator


class QwenRealtimeClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str = "qwen-audio-3.0-realtime-flash",
        voice: str = "longanqian",
        instructions: str = "",
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.voice = voice
        self.instructions = instructions
        self.ws = None

    async def connect(self):
        url = f"{self.base_url}?model={self.model}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-DashScope-DataInspection": "disable",
        }
        self.ws = await websockets.connect(url, additional_headers=headers)

        session_config = {
            "modalities": ["text", "audio"],
            "voice": self.voice,
            "instructions": self.instructions,
            "input_audio_format": "pcm",
            "output_audio_format": "pcm",
            "turn_detection": None,
        }
        await self._send("session.update", {"session": session_config})

    async def _send(self, event_type: str, data: dict = None):
        event = {"type": event_type, "event_id": f"evt_{int(time.time() * 1000)}"}
        if data:
            event.update(data)
        await self.ws.send(json.dumps(event))

    async def send_audio(self, pcm_bytes: bytes):
        audio_b64 = base64.b64encode(pcm_bytes).decode()
        await self._send("input_audio_buffer.append", {"audio": audio_b64})

    async def commit_and_response(self):
        await self._send("input_audio_buffer.commit")
        await self._send("response.create")

    async def receive_events(self) -> AsyncGenerator[dict, None]:
        async for message in self.ws:
            yield json.loads(message)

    async def close(self):
        if self.ws:
            await self.ws.close()
