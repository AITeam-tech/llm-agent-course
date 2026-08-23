from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from aliyun_speech import (
    TTS_VOICE_OPTIONS,
    AliyunASR,
    AliyunTTS,
    MockASR,
    MockTTS,
    NLSCredential,
    nls_config_from_env,
)
from qwen_llm import MockLLM, QwenChatClient, llm_config_from_env
from bailian_speech import BailianASR, BailianTTS, bailian_config_from_env


load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI(title="阿里云电商智能客服语音机器人")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

DEFAULT_SYSTEM_PROMPT_FILE = BASE_DIR / "prompts" / "ecommerce_customer_system.txt"
FALLBACK_SYSTEM_PROMPT = "你是一个中文智能客服，请简短、自然、准确地回答。"

def _demo_mode() -> bool:
    return os.getenv("DEMO_MODE", "false").lower() in {"1", "true", "yes", "on"}


def _system_prompt() -> str:
    """Load a UTF-8 prompt file; keep an inline env fallback for compatibility."""
    configured_path = os.getenv("SYSTEM_PROMPT_FILE", "").strip()
    prompt_path = Path(configured_path) if configured_path else DEFAULT_SYSTEM_PROMPT_FILE
    if not prompt_path.is_absolute():
        prompt_path = BASE_DIR / prompt_path
    try:
        prompt = prompt_path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        prompt = ""
    return prompt or os.getenv("SYSTEM_PROMPT", "").strip() or FALLBACK_SYSTEM_PROMPT


def _bailian_env_state() -> tuple[bool, bool]:
    """Return whether the Bailian API key and workspace are both configured."""
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    api_configured = bool(api_key and api_key != "sk-replace-me")
    workspace_configured = bool(
        workspace_id and workspace_id != "replace-with-workspace-id"
    )
    return api_configured, workspace_configured


def _nls_env_configured() -> bool:
    return all(
        os.getenv(name, "").strip()
        for name in (
            "ALIYUN_ACCESS_KEY_ID",
            "ALIYUN_ACCESS_KEY_SECRET",
            "NLS_APP_KEY",
        )
    )


def _validate_bailian_env() -> None:
    api_configured, workspace_configured = _bailian_env_state()
    if api_configured == workspace_configured:
        return
    # Keep the legacy NLS adapter usable when all of its credentials are
    # present; otherwise fail early with the missing Bailian variable instead
    # of silently selecting a provider that cannot start.
    if _nls_env_configured():
        return
    missing = []
    if not api_configured:
        missing.append("DASHSCOPE_API_KEY")
    if not workspace_configured:
        missing.append("DASHSCOPE_WORKSPACE_ID")
    raise RuntimeError(
        "百炼真实模式配置不完整，缺少 "
        + ", ".join(missing)
        + "。请从 .env.example 创建 .env 后填写，或将 DEMO_MODE=true 用于本地演示。"
    )


def build_services() -> tuple[Any, Any, Any, str]:
    if _demo_mode():
        return MockASR(), MockLLM(), MockTTS(), "demo"

    _validate_bailian_env()
    bailian = bailian_config_from_env()
    if bailian is not None:
        llm_model = os.getenv("LLM_MODEL", os.getenv("QWEN_MODEL", "qwen3.8-max"))
        llm_base_url = os.getenv("QWEN_BASE_URL", "").strip() or (
            f"https://{bailian.workspace_id}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
        )
        return (
            BailianASR(bailian),
            QwenChatClient(
                api_key=bailian.api_key,
                model=llm_model,
                base_url=llm_base_url,
                system_prompt=_system_prompt(),
                workspace_id=bailian.workspace_id,
            ),
            BailianTTS(bailian),
            "aliyun-bailian",
        )

    nls = nls_config_from_env()
    llm = llm_config_from_env()
    missing = [
        name
        for name, value in {
            "ALIYUN_ACCESS_KEY_ID": nls.access_key_id,
            "ALIYUN_ACCESS_KEY_SECRET": nls.access_key_secret,
            "NLS_APP_KEY": nls.app_key,
            "DASHSCOPE_API_KEY": llm["api_key"],
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError("缺少环境变量: " + ", ".join(missing))
    credential = NLSCredential(nls)
    return (
        AliyunASR(nls, credential),
        QwenChatClient(
            api_key=llm["api_key"],
            model=llm["model"],
            base_url=llm["base_url"],
            system_prompt=_system_prompt(),
        ),
        AliyunTTS(nls, credential),
        "aliyun",
    )


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    if _demo_mode():
        mode = "demo"
    elif bailian_config_from_env() is not None:
        mode = "aliyun-bailian"
    elif _bailian_env_state() != (False, False):
        mode = "aliyun-nls" if _nls_env_configured() else "configuration-required"
    else:
        mode = "aliyun-nls"
    return {"status": "ok", "mode": mode}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    send_lock = asyncio.Lock()
    audio_buffer = bytearray()
    history: list[dict[str, str]] = []
    current_voice = os.getenv("TTS_VOICE", "siyue").strip()
    # The page exposes stable UI voice IDs; Bailian's realtime TTS uses names
    # such as Cherry internally and the adapter maps the UI IDs when calling it.
    if current_voice not in {option["id"] for option in TTS_VOICE_OPTIONS}:
        current_voice = "siyue"
    processing_task: asyncio.Task[None] | None = None
    turn_number = 0

    async def send_json(message: dict[str, Any]) -> None:
        async with send_lock:
            await ws.send_text(json.dumps(message, ensure_ascii=False))

    async def send_audio(data: bytes) -> None:
        async with send_lock:
            await ws.send_bytes(data)

    try:
        try:
            asr, llm, tts, provider = build_services()
        except RuntimeError as exc:
            await send_json({"type": "error", "message": str(exc)})
            await ws.close(code=1011)
            return

        await send_json(
            {
                "type": "ready",
                "provider": provider,
                "voice": current_voice,
                "voice_options": list(TTS_VOICE_OPTIONS),
                "message": "演示模式已就绪" if provider == "demo" else "阿里云语音服务已就绪",
            }
        )

        async def process_turn(
            turn_id: str,
            pcm: bytes | None,
            voice: str,
            transcript_override: str | None = None,
            force_voice: bool = False,
        ) -> None:
            nonlocal history
            try:
                await send_json({"type": "turn.started", "turn_id": turn_id})
                # Voice turns use the dedicated ASR adapter. Text turns are a
                # useful browser fallback and intentionally bypass ASR and TTS
                # while keeping the LLM response path and conversation history.
                if transcript_override is not None:
                    transcript = transcript_override.strip()
                elif provider == "aliyun-bailian":
                    transcript = (await asyncio.to_thread(asr.transcribe, pcm or b"")).strip()
                else:
                    transcript = (await asr.transcribe(pcm or b"")).strip()
                if not transcript:
                    await send_json(
                        {
                            "type": "error",
                            "code": "asr.empty",
                            "message": "没有识别到清晰语音",
                        }
                    )
                    return
                await send_json(
                    {
                        "type": "asr.final",
                        "turn_id": turn_id,
                        "text": transcript,
                        "source": "browser-asr" if force_voice else "text" if transcript_override is not None else "asr",
                    }
                )
                response_mode = "voice" if force_voice else "text" if transcript_override is not None else "voice"

                messages = [*history, {"role": "user", "content": transcript}]
                answer_parts: list[str] = []
                async for delta in llm.stream_reply(messages):
                    answer_parts.append(delta)
                    await send_json({"type": "assistant.delta", "turn_id": turn_id, "text": delta})
                answer = "".join(answer_parts).strip()
                if not answer:
                    answer = "我暂时没有生成回答，请再试一次。"

                await send_json(
                    {
                        "type": "assistant.text",
                        "turn_id": turn_id,
                        "text": answer,
                        "mode": response_mode,
                    }
                )
                if response_mode == "voice":
                    if provider == "aliyun-bailian":
                        audio_chunks = await asyncio.to_thread(
                            tts.synthesize, answer, voice=voice
                        )
                    else:
                        audio_chunks = await tts.synthesize(answer, voice=voice)
                    for audio_chunk in audio_chunks:
                        await send_audio(audio_chunk)
                await send_json(
                    {"type": "assistant.done", "turn_id": turn_id, "mode": response_mode}
                )
                history.extend(
                    [
                        {"role": "user", "content": transcript},
                        {"role": "assistant", "content": answer},
                    ]
                )
            except asyncio.CancelledError:
                await send_json({"type": "turn.cancelled", "turn_id": turn_id})
                raise
            except Exception as exc:
                logger.exception("turn %s failed", turn_id)
                await send_json({"type": "error", "turn_id": turn_id, "message": str(exc)})

        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                audio_buffer.extend(message["bytes"])
                continue
            if message.get("text") is None:
                continue

            data = json.loads(message["text"])
            message_type = data.get("type")
            if message_type == "start":
                audio_buffer.clear()
                await send_json({"type": "recording.started"})
            elif message_type == "commit":
                if processing_task and not processing_task.done():
                    await send_json({"type": "error", "message": "上一轮回答还没有结束"})
                    continue
                if len(audio_buffer) < 320:
                    await send_json({"type": "error", "message": "录音太短，请说完整一句话"})
                    continue
                turn_number += 1
                turn_id = f"turn_{turn_number}_{uuid.uuid4().hex[:6]}"
                pcm = bytes(audio_buffer)
                audio_buffer.clear()
                # Demo-only browser ASR can provide a transcript when cloud
                # credentials are not configured. Real providers always use
                # the server-side ASR adapter and ignore this hint.
                browser_transcript = None
                if provider == "demo":
                    browser_transcript = str(data.get("transcript", "")).strip() or None
                processing_task = asyncio.create_task(
                    process_turn(
                        turn_id,
                        pcm,
                        current_voice,
                        transcript_override=browser_transcript,
                        force_voice=browser_transcript is not None,
                    )
                )
            elif message_type == "text":
                if processing_task and not processing_task.done():
                    await send_json({"type": "error", "message": "上一轮回答还没有结束"})
                    continue
                text = str(data.get("text", "")).strip()
                if not text:
                    await send_json({"type": "error", "message": "请输入要咨询的内容"})
                    continue
                turn_number += 1
                turn_id = f"turn_{turn_number}_{uuid.uuid4().hex[:6]}"
                processing_task = asyncio.create_task(
                    process_turn(turn_id, None, current_voice, transcript_override=text)
                )
            elif message_type == "interrupt":
                if processing_task and not processing_task.done():
                    processing_task.cancel()
                    await asyncio.gather(processing_task, return_exceptions=True)
                    processing_task = None
                await send_json({"type": "interrupted"})
            elif message_type == "clear":
                history.clear()
                audio_buffer.clear()
                await send_json({"type": "cleared"})
            elif message_type == "voice.update":
                requested_voice = str(data.get("voice", "")).strip()
                valid_voices = {option["id"] for option in TTS_VOICE_OPTIONS}
                if requested_voice not in valid_voices:
                    await send_json(
                        {
                            "type": "error",
                            "code": "voice.invalid",
                            "message": "暂不支持该音色，请重新选择",
                            "voice_options": list(TTS_VOICE_OPTIONS),
                        }
                    )
                    continue
                current_voice = requested_voice
                await send_json({"type": "voice.updated", "voice": current_voice})
            elif message_type == "ping":
                await send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("websocket session failed")
    finally:
        if processing_task and not processing_task.done():
            processing_task.cancel()
            await asyncio.gather(processing_task, return_exceptions=True)
        logger.info("voice session closed")


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.getenv("SERVER_PORT", "8020")),
        log_level="info",
    )
