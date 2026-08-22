from __future__ import annotations

import threading


class SoundDeviceAudio:
    """Optional local microphone/speaker adapter for the CLI demo."""

    def __init__(self, sample_rate: int, frame_samples: int, speaker_sample_rate: int = 24_000) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError("缺少 sounddevice，请先 pip install -r requirements.txt。") from exc
        self.sd = sd
        self.sample_rate = sample_rate
        self.frame_samples = frame_samples
        self._speaker = sd.RawOutputStream(
            samplerate=speaker_sample_rate,
            channels=1,
            dtype="int16",
        )

    def start_speaker(self) -> None:
        self._speaker.start()

    def play(self, pcm16: bytes) -> None:
        self._speaker.write(pcm16)

    def capture(self, on_frame, stop_event: threading.Event) -> None:
        with self.sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.frame_samples,
            channels=1,
            dtype="int16",
        ) as microphone:
            while not stop_event.is_set():
                data, _overflowed = microphone.read(self.frame_samples)
                on_frame(bytes(data))

    def close(self) -> None:
        self._speaker.stop()
        self._speaker.close()
