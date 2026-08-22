from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from voice_agent_demo.clients.asr import FunAsrRealtimeClient
from voice_agent_demo.clients.llm import QwenChatClient
from voice_agent_demo.clients.tts import QwenTtsRealtimeClient
from voice_agent_demo.config import Settings
from voice_agent_demo.orchestrator import VoiceOrchestrator
from voice_agent_demo.robots import (
    ECOMMERCE_VOICE_ROBOT,
    ROBOTS,
    RobotProfile,
    robot_to_dict,
)


ECOMMERCE_ROBOT_ID = ECOMMERCE_VOICE_ROBOT.id


WEB_DIR = Path(__file__).resolve().parent / "web"


class BrowserSession:
    """Bridge one browser WebSocket to independent ASR, LLM and TTS clients."""

    def __init__(self, websocket: WebSocket, settings: Settings, robot: RobotProfile) -> None:
        self.websocket = websocket
        self.settings = settings
        self.robot = robot
        self.loop = asyncio.get_running_loop()
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.closed = False
        self.asr_started = False
        self._asr_start_lock = asyncio.Lock()
        robot_settings = replace(settings, tts_voice=robot.voice)
        self.tts = QwenTtsRealtimeClient(
            robot_settings,
            on_audio=lambda audio: self.emit(
                {
                    "type": "tts_audio",
                    "audio": base64.b64encode(audio).decode("ascii"),
                }
            ),
            on_error=lambda error: self.emit({"type": "error", "message": str(error)}),
        )
        self.llm = QwenChatClient(settings, system_prompt=robot.system_prompt)
        self.orchestrator = VoiceOrchestrator(
            self.llm,
            self.tts,
            on_user_text=lambda text: self.emit({"type": "user_text", "text": text}),
            on_assistant_delta=lambda text: self.emit(
                {"type": "assistant_delta", "text": text}
            ),
            on_error=lambda error: self.emit({"type": "error", "message": str(error)}),
        )
        self.asr = FunAsrRealtimeClient(
            settings,
            on_partial=lambda text: self.emit({"type": "asr_partial", "text": text}),
            on_final=self.orchestrator.submit_asr_final,
            on_error=lambda error: self.emit({"type": "error", "message": str(error)}),
        )

    def emit(self, event: dict[str, Any]) -> None:
        if self.closed:
            return
        asyncio.run_coroutine_threadsafe(self.events.put(event), self.loop)

    async def start(self) -> None:
        await asyncio.to_thread(self.tts.start)

    async def ensure_asr_started(self) -> None:
        if self.asr_started:
            return
        async with self._asr_start_lock:
            if self.asr_started:
                return
            await asyncio.to_thread(self.asr.start)
            self.asr_started = True

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        await asyncio.to_thread(self.asr.close)
        await asyncio.to_thread(self.orchestrator.stop)
        await asyncio.to_thread(self.tts.close)


def create_app(settings: Settings | None = None) -> FastAPI:
    load_dotenv()
    app = FastAPI(title="Strict Voice Agent Demo")
    app.state.settings = settings
    app.state.robots = ROBOTS

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "strict-voice-agent-demo"}

    @app.get("/api/robots")
    async def list_robots() -> list[dict[str, object]]:
        return [robot_to_dict(robot) for robot in app.state.robots.values()]

    @app.get("/api/robots/{robot_id}")
    async def get_robot(robot_id: str) -> dict[str, object]:
        from fastapi import HTTPException

        robot = app.state.robots.get(robot_id)
        if robot is None:
            raise HTTPException(status_code=404, detail="机器人不存在")
        return robot_to_dict(robot)

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        session: BrowserSession | None = None
        sender: asyncio.Task[None] | None = None

        async def send_events() -> None:
            assert session is not None
            while True:
                event = await session.events.get()
                await websocket.send_json(event)

        try:
            active_settings = app.state.settings or Settings.from_env()
            robot_id = websocket.query_params.get("robot_id", ECOMMERCE_ROBOT_ID)
            robot = app.state.robots.get(robot_id)
            if robot is None:
                await websocket.send_json({"type": "error", "message": "机器人不存在"})
                await websocket.close(code=1008)
                return
            session = BrowserSession(websocket, active_settings, robot)
            sender = asyncio.create_task(send_events())
            await session.start()
            await websocket.send_json(
                {
                    "type": "ready",
                    "robot": robot_to_dict(robot),
                    "audio": {
                        "input_sample_rate": active_settings.asr_sample_rate,
                        "output_sample_rate": active_settings.tts_sample_rate,
                    },
                }
            )

            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    await session.ensure_asr_started()
                    await asyncio.to_thread(session.asr.send_audio, message["bytes"])
                    continue
                raw_text = message.get("text")
                if not raw_text:
                    continue
                command = json.loads(raw_text)
                command_type = command.get("type")
                if command_type == "text" and command.get("text", "").strip():
                    session.orchestrator.submit_asr_final(command["text"])
                elif command_type == "clear_tts":
                    await asyncio.to_thread(session.tts.clear)
                elif command_type == "stop":
                    break
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            if session is not None and not session.closed:
                await websocket.send_json({"type": "error", "message": str(exc)})
        finally:
            if sender is not None:
                sender.cancel()
            if session is not None:
                await session.close()

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


app = create_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the browser voice demo")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
