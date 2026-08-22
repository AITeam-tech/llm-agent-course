from __future__ import annotations

import threading

from dotenv import load_dotenv

from voice_agent_demo.audio import SoundDeviceAudio
from voice_agent_demo.clients.asr import FunAsrRealtimeClient
from voice_agent_demo.clients.llm import QwenChatClient
from voice_agent_demo.clients.tts import QwenTtsRealtimeClient
from voice_agent_demo.config import Settings
from voice_agent_demo.orchestrator import VoiceOrchestrator


def main() -> None:
    load_dotenv()
    settings = Settings.from_env()
    audio = SoundDeviceAudio(
        settings.asr_sample_rate,
        settings.asr_frame_samples,
        settings.tts_sample_rate,
    )
    stop_event = threading.Event()

    def on_error(error) -> None:
        print(f"\n[错误] {error}")

    tts = QwenTtsRealtimeClient(settings, on_audio=audio.play, on_error=on_error)
    llm = QwenChatClient(settings)
    orchestrator = VoiceOrchestrator(
        llm,
        tts,
        on_user_text=lambda text: print(f"\n用户：{text}"),
        on_assistant_delta=lambda text: print(text, end="", flush=True),
        on_error=on_error,
    )
    asr = FunAsrRealtimeClient(
        settings,
        on_partial=lambda text: print(f"\r识别中：{text}", end="", flush=True),
        on_final=orchestrator.submit_asr_final,
        on_error=on_error,
    )

    print("正在连接 ASR、LLM、TTS，按 Ctrl+C 退出。")
    try:
        audio.start_speaker()
        tts.start()
        asr.start()
        audio.capture(asr.send_audio, stop_event)
    except KeyboardInterrupt:
        print("\n正在退出...")
    finally:
        stop_event.set()
        asr.close()
        orchestrator.stop()
        tts.close()
        audio.close()


if __name__ == "__main__":
    main()
