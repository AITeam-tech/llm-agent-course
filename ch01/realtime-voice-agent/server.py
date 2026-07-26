import json
import asyncio
import os
import base64
import logging
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from qwen_realtime import QwenRealtimeClient

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI(title="Qwen 语音对话 Demo")
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def index():
    return FileResponse("static/index.html")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    logger.info("Browser WS connected")

    api_key = os.getenv("DASHSCOPE_API_KEY")
    model = os.getenv("QWEN_MODEL", "qwen-audio-3.0-realtime-flash")
    voice = os.getenv("QWEN_VOICE", "longanqian")
    base_url = os.getenv("QWEN_BASE_URL", "wss://dashscope.aliyuncs.com/api-ws/v1/realtime")

    if not api_key:
        await ws.send_text(json.dumps({"type": "error", "message": "请在 .env 中配置 DASHSCOPE_API_KEY"}))
        await ws.close()
        return

    qwen = None
    recv_task = None
    forward_task = None

    try:
        qwen = QwenRealtimeClient(api_key=api_key, base_url=base_url, model=model, voice=voice,
                                  instructions="你是智能对话助手，请用中文简短自然地回答。")
        await qwen.connect()
        logger.info("Qwen API connected")
        await ws.send_text(json.dumps({"type": "ready", "message": "已连接 Qwen Realtime API"}))

        # Forward Qwen events -> browser
        async def recv_events():
            try:
                async for event in qwen.receive_events():
                    t = event.get("type")
                    logger.info(f"Qwen event: {t}")

                    if t == "response.audio.delta":
                        audio_bytes = base64.b64decode(event["delta"])
                        logger.info(f"Audio to browser: {len(audio_bytes)} bytes")
                        await ws.send_bytes(audio_bytes)

                    elif t == "conversation.item.input_audio_transcription.completed":
                        transcript = event.get("transcript", "")
                        logger.info(f"User transcript: '{transcript}'")
                        await ws.send_text(json.dumps({"type": "user_transcript", "text": transcript}))

                    elif t == "response.audio_transcript.delta":
                        delta = event.get("delta", "")
                        await ws.send_text(json.dumps({"type": "ai_transcript_delta", "text": delta}))

                    elif t == "response.audio_transcript.done":
                        transcript = event.get("transcript", "")
                        logger.info(f"AI transcript: '{transcript}'")
                        await ws.send_text(json.dumps({"type": "ai_transcript", "text": transcript}))

                    elif t == "response.done":
                        logger.info("Response done")

                    elif t == "error":
                        err_msg = event.get("error", {}).get("message", "未知错误")
                        logger.error(f"Qwen error: {err_msg}")
                        await ws.send_text(json.dumps({"type": "error", "message": err_msg}))

                    elif t in ("session.created", "session.updated", "response.created",
                               "response.output_item.added", "conversation.item.created",
                               "response.content_part.added", "response.audio.done",
                               "response.content_part.done", "response.output_item.done",
                               "input_audio_buffer.committed"):
                        pass
                    else:
                        logger.info(f"Unhandled event: {t}")
            except Exception as e:
                logger.warning(f"recv_events ended: {e}")

        # Single receive loop: dispatch browser messages by type
        async def receive_browser():
            try:
                while True:
                    message = await ws.receive()
                    if message["type"] == "websocket.receive":
                        if "text" in message:
                            data = json.loads(message["text"])
                            msg_type = data.get("type")
                            logger.info(f"Browser text: {msg_type}")
                            if msg_type == "commit" and qwen and qwen.ws:
                                logger.info("Commit + response.create")
                                await qwen.commit_and_response()
                            elif msg_type == "ping":
                                await ws.send_text(json.dumps({"type": "pong"}))
                        elif "bytes" in message:
                            audio_data = message["bytes"]
                            logger.info(f"Browser audio: {len(audio_data)} bytes")
                            if qwen and qwen.ws:
                                await qwen.send_audio(audio_data)
                    elif message["type"] == "websocket.disconnect":
                        break
            except Exception as e:
                logger.warning(f"receive_browser ended: {e}")

        recv_task = asyncio.create_task(recv_events())
        forward_task = asyncio.create_task(receive_browser())
        await asyncio.gather(recv_task, forward_task)

    except WebSocketDisconnect:
        logger.info("Browser WS disconnected")
    except Exception as e:
        logger.error(f"Error: {e}")
        try:
            await ws.send_text(json.dumps({"type": "error", "message": str(e)}))
        except Exception:
            pass
    finally:
        if recv_task:
            recv_task.cancel()
        if forward_task:
            forward_task.cancel()
        if qwen:
            await qwen.close()
        logger.info("Session cleaned up")


if __name__ == "__main__":
    port = int(os.getenv("SERVER_PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
