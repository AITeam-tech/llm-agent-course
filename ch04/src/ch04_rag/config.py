from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import dotenv_values


class ConfigurationError(RuntimeError):
    pass


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    elasticsearch_url: str
    elasticsearch_index: str
    embedding_model_id: str
    reranker_model_id: str
    model_cache_dir: Path
    device: str
    hf_endpoint: str
    llm_api_key: str | None
    llm_base_url: str | None
    llm_model_id: str | None
    llm_remote_enabled: bool
    candidate_limit: int = 20
    final_limit: int = 4
    rrf_rank_constant: int = 60
    max_history_turns: int = 6

    @classmethod
    def from_env(cls, *, root: Path | None = None) -> "Settings":
        resolved_root = root or project_root()
        local_values = dotenv_values(resolved_root / ".env")
        values = {**local_values, **os.environ}

        def get(name: str, default: str | None = None) -> str | None:
            value = values.get(name, default)
            return str(value).strip() if value is not None else None

        cache_dir = Path(get("RAG_MODEL_CACHE_DIR", "data/rag-models") or "data/rag-models")
        if not cache_dir.is_absolute():
            cache_dir = resolved_root / cache_dir
        return cls(
            elasticsearch_url=get("ELASTICSEARCH_URL", "http://127.0.0.1:9202") or "",
            elasticsearch_index=get("ELASTICSEARCH_INDEX", "ch04-rag-shipments") or "",
            embedding_model_id=get("EMBEDDING_MODEL_ID", "BAAI/bge-m3") or "",
            reranker_model_id=get("RERANKER_MODEL_ID", "BAAI/bge-reranker-base") or "",
            model_cache_dir=cache_dir,
            device=get("RAG_DEVICE", "auto") or "auto",
            hf_endpoint=get("HF_ENDPOINT", "https://hf-mirror.com") or "https://hf-mirror.com",
            llm_api_key=get("LLM_API_KEY"),
            llm_base_url=get("LLM_BASE_URL"),
            llm_model_id=get("LLM_MODEL_ID"),
            llm_remote_enabled=(get("LLM_REMOTE_ENABLED", "false") or "false").lower()
            in {"1", "true", "yes"},
        )

    def require_llm(self) -> None:
        missing = [
            name
            for name, value in {
                "LLM_API_KEY": self.llm_api_key,
                "LLM_BASE_URL": self.llm_base_url,
                "LLM_MODEL_ID": self.llm_model_id,
            }.items()
            if not value
        ]
        if not self.llm_remote_enabled:
            missing.append("LLM_REMOTE_ENABLED=true")
        if missing:
            raise ConfigurationError("Real LLM is not configured: " + ", ".join(missing))
