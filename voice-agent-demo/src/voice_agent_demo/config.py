from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_key: str
    workspace_id: str
    asr_model: str = "qwen-audio-3.0-asr-flash-streaming"
    llm_model: str = "qwen3.8-max"
    tts_model: str = "qwen3-tts-flash-realtime"
    tts_voice: str = "Cherry"
    asr_sample_rate: int = 16_000
    asr_frame_samples: int = 640
    tts_sample_rate: int = 24_000
    language_type: str = "Chinese"
    system_prompt: str = "你是一个中文智能客服，回答简洁、准确、友好，不要使用 Markdown。"

    @classmethod
    def from_env(cls) -> "Settings":
        api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
        workspace_id = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
        if not api_key or api_key == "sk-replace-me":
            raise ValueError("DASHSCOPE_API_KEY 未配置，请从 .env.example 创建 .env 后填写。")
        if not workspace_id or workspace_id == "replace-with-workspace-id":
            raise ValueError("DASHSCOPE_WORKSPACE_ID 未配置，请填写百炼业务空间 ID。")

        return cls(
            api_key=api_key,
            workspace_id=workspace_id,
            asr_model=os.getenv("ASR_MODEL", cls.asr_model),
            llm_model=os.getenv("LLM_MODEL", cls.llm_model),
            tts_model=os.getenv("TTS_MODEL", cls.tts_model),
            tts_voice=os.getenv("TTS_VOICE", cls.tts_voice),
            asr_sample_rate=int(os.getenv("ASR_SAMPLE_RATE", cls.asr_sample_rate)),
            asr_frame_samples=int(os.getenv("ASR_FRAME_SAMPLES", cls.asr_frame_samples)),
            tts_sample_rate=int(os.getenv("TTS_SAMPLE_RATE", cls.tts_sample_rate)),
            language_type=os.getenv("LANGUAGE_TYPE", cls.language_type),
            system_prompt=os.getenv("SYSTEM_PROMPT", cls.system_prompt),
        )

    @property
    def asr_url(self) -> str:
        return f"wss://{self.workspace_id}.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference"

    @property
    def llm_base_url(self) -> str:
        return f"https://{self.workspace_id}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"

    @property
    def tts_url(self) -> str:
        # Qwen-TTS-Realtime 官方 WebSocket 地址使用 dashscope.aliyuncs.com。
        return f"wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model={self.tts_model}"
