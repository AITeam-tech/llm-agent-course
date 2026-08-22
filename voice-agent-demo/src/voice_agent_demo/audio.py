from __future__ import annotations

from array import array
import threading


class SoundDeviceAudio:
    """Optional local microphone/speaker adapter for the CLI demo."""

    def __init__(
        self,
        sample_rate: int,
        frame_samples: int,
        speaker_sample_rate: int = 24_000,
        input_device: int | str | None = None,
        output_device: int | str | None = None,
        output_channels: int = 2,
    ) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError("缺少 sounddevice，请先 pip install -r requirements.txt。") from exc
        self.sd = sd
        self.sample_rate = sample_rate
        self.frame_samples = frame_samples
        self.input_device = input_device
        self.output_device = output_device
        self.output_channels = output_channels
        self._speaker = sd.RawOutputStream(
            samplerate=speaker_sample_rate,
            channels=output_channels,
            dtype="int16",
            device=output_device,
        )

    def start_speaker(self) -> None:
        self._speaker.start()

    def play(self, pcm16: bytes) -> None:
        if self.output_channels > 1:
            mono = array("h")
            mono.frombytes(pcm16)
            stereo = array("h")
            for sample in mono:
                for _ in range(self.output_channels):
                    stereo.append(sample)
            pcm16 = stereo.tobytes()
        self._speaker.write(pcm16)

    def capture(self, on_frame, stop_event: threading.Event) -> None:
        def callback(indata, _frames, _time, _status) -> None:
            if not stop_event.is_set():
                on_frame(bytes(indata))

        with self.sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.frame_samples,
            channels=1,
            dtype="int16",
            device=self.input_device,
            callback=callback,
        ) as microphone:
            stop_event.wait()

    def close(self) -> None:
        self._speaker.stop()
        self._speaker.close()
