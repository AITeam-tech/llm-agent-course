"""Test Qwen Realtime API with actual audio"""
import json
import base64
import asyncio
import struct
import math
from dotenv import load_dotenv
import os
import websockets

load_dotenv()

async def test():
    api_key = os.getenv("DASHSCOPE_API_KEY")
    model = os.getenv("QWEN_MODEL", "qwen-audio-3.0-realtime-flash")
    base_url = os.getenv("QWEN_BASE_URL", "wss://dashscope.aliyuncs.com/api-ws/v1/realtime")
    voice = os.getenv("QWEN_VOICE", "longanqian")

    url = f"{base_url}?model={model}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-DashScope-DataInspection": "disable",
    }

    print(f"Connecting to {url}...")
    ws = await websockets.connect(url, additional_headers=headers)
    print("Connected!")

    # Session config (manual mode)
    await ws.send(json.dumps({
        "type": "session.update",
        "session": {
            "modalities": ["text", "audio"],
            "voice": voice,
            "instructions": "请用中文简短回答",
            "input_audio_format": "pcm",
            "output_audio_format": "pcm",
            "turn_detection": None,
        }
    }))
    print("Session config sent")

    # Wait for session.created
    resp = json.loads(await ws.recv())
    print(f"After session.update: {resp.get('type')}")

    # Generate 2 seconds of test audio: 440Hz tone at 16kHz
    sample_rate = 16000
    duration = 2
    num_samples = sample_rate * duration
    pcm_data = []
    for i in range(num_samples):
        sample = int(math.sin(2 * math.pi * 440 * i / sample_rate) * 30000)
        pcm_data.append(struct.pack('<h', sample))
    audio_bytes = b''.join(pcm_data)
    print(f"Generated {len(audio_bytes)} bytes of test audio ({duration}s at {sample_rate}Hz)")

    # Send audio in chunks
    chunk_size = 2048 * 2  # 2048 samples * 2 bytes
    for offset in range(0, len(audio_bytes), chunk_size):
        chunk = audio_bytes[offset:offset + chunk_size]
        audio_b64 = base64.b64encode(chunk).decode()
        await ws.send(json.dumps({
            "type": "input_audio_buffer.append",
            "audio": audio_b64,
        }))
        await asyncio.sleep(0.01)

    print("Audio sent, committing...")

    # Commit
    await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
    await asyncio.sleep(0.5)

    # Check for commit response
    # The commit doesn't have a direct response, so just proceed

    # Response create
    await ws.send(json.dumps({"type": "response.create"}))
    print("Response requested, waiting for events...")

    # Read events for 15 seconds
    event_count = 0
    try:
        while True:
            resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
            event_count += 1
            t = resp.get("type")
            print(f"[{event_count}] Event: {t}")

            if t == "response.audio.delta":
                delta = resp.get("delta", "")
                audio_len = len(base64.b64decode(delta))
                print(f"  -> Audio delta: {audio_len} bytes")
            elif t == "response.audio_transcript.delta":
                print(f"  -> Transcript delta: {resp.get('delta', '')}")
            elif t == "response.audio_transcript.done":
                transcript = resp.get("transcript", "")
                print(f"  -> Final transcript: {transcript}")
            elif t == "conversation.item.input_audio_transcription.completed":
                transcript = resp.get("transcript", "")
                print(f"  -> User transcript: '{transcript}'")
            elif t == "response.done":
                print("  -> Response complete!")
                break
            elif t == "error":
                err = resp.get("error", {})
                print(f"  -> ERROR: {err.get('code')}: {err.get('message')}")
                break
            elif t == "response.created":
                pass
            elif t == "conversation.item.created":
                pass
    except asyncio.TimeoutError:
        print("Timeout waiting for events")

    print(f"\nTotal events received: {event_count}")
    await ws.close()
    print("Done!")

if __name__ == "__main__":
    asyncio.run(test())
