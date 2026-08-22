from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator

from voice_agent_demo.clients.llm import QwenChatClient
from voice_agent_demo.clients.tts import QwenTtsRealtimeClient


class VoiceOrchestrator:
    """Routes final ASR text -> LLM text stream -> TTS text chunks."""

    _PUNCTUATION = set("。！？；!?;\n")

    def __init__(
        self,
        llm: QwenChatClient,
        tts: QwenTtsRealtimeClient,
        on_user_text: Callable[[str], None] | None = None,
        on_assistant_delta: Callable[[str], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self.llm = llm
        self.tts = tts
        self.on_user_text = on_user_text or (lambda _text: None)
        self.on_assistant_delta = on_assistant_delta or (lambda _text: None)
        self.on_error = on_error or (lambda _error: None)
        self.history: list[dict[str, str]] = []
        self._turns: queue.Queue[str | None] = queue.Queue()
        self._worker = threading.Thread(target=self._work, daemon=True)
        self._worker.start()

    def submit_asr_final(self, text: str) -> None:
        if text.strip():
            self._turns.put(text.strip())

    def stop(self) -> None:
        self._turns.put(None)
        self._worker.join(timeout=2)

    def _work(self) -> None:
        while True:
            text = self._turns.get()
            try:
                if text is None:
                    return
                self._handle_turn(text)
            except Exception as exc:
                self.on_error(exc)
            finally:
                self._turns.task_done()

    def _handle_turn(self, user_text: str) -> None:
        self.on_user_text(user_text)
        reply_parts: list[str] = []
        tts_buffer = ""
        for delta in self.llm.stream_reply(user_text, tuple(self.history)):
            reply_parts.append(delta)
            self.on_assistant_delta(delta)
            tts_buffer += delta
            ready, tts_buffer = self._take_sentences(tts_buffer)
            for sentence in ready:
                self.tts.speak(sentence)
        if tts_buffer.strip():
            self.tts.speak(tts_buffer)

        assistant_text = "".join(reply_parts).strip()
        self.history.extend(
            [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": assistant_text},
            ]
        )

    def _take_sentences(self, text: str) -> tuple[list[str], str]:
        ready: list[str] = []
        start = 0
        for index, char in enumerate(text):
            if char in self._PUNCTUATION:
                sentence = text[start : index + 1].strip()
                if sentence:
                    ready.append(sentence)
                start = index + 1
        return ready, text[start:]
