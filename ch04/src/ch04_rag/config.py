from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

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
    llm_api_key: str | None
    llm_base_url: str | None
    llm_model_id: str | None
    llm_remote_enabled: bool
    elasticsearch_username: str | None = None
    elasticsearch_password: str | None = None
    elasticsearch_request_timeout: int = 30
    elasticsearch_max_retries: int = 3
    candidate_limit: int = 20
    final_limit: int = 4
    rrf_rank_constant: int = 60
    # 命中 chunk 后向前/向后取的兄弟 chunk 数，用于上下文扩展（窗口扩展）
    context_window: int = 1
    max_history_turns: int = 6
    embedding_dimensions: int = 1024
    embedding_normalization: str = "none"
    query_protected_entity_patterns: tuple[str, ...] = ()
    product_types: frozenset[str] = frozenset()

    @classmethod
    def from_env(cls, *, root: Path | None = None) -> "Settings":
        resolved_root = root or project_root()
        local_values = dotenv_values(resolved_root / ".env")
        values = {**local_values, **os.environ}

        def get(name: str, default: str | None = None) -> str | None:
            value = values.get(name, default)
            return str(value).strip() if value is not None else None

        elasticsearch_url = get("ELASTICSEARCH_URL")
        elasticsearch_username = get("ELASTICSEARCH_USERNAME")
        elasticsearch_password = get("ELASTICSEARCH_PASSWORD")
        if not elasticsearch_url:
            raise ConfigurationError("ELASTICSEARCH_URL is required")
        if not elasticsearch_username or not elasticsearch_password:
            raise ConfigurationError(
                "ELASTICSEARCH_USERNAME and ELASTICSEARCH_PASSWORD are required"
            )
        protected_patterns_raw = get("QUERY_PROTECTED_ENTITY_PATTERNS") or "[]"
        try:
            protected_patterns_payload = json.loads(protected_patterns_raw)
        except json.JSONDecodeError as exc:
            raise ConfigurationError(
                "QUERY_PROTECTED_ENTITY_PATTERNS must be a JSON array of regex strings"
            ) from exc
        if not isinstance(protected_patterns_payload, list) or not all(
            isinstance(pattern, str) and pattern.strip()
            for pattern in protected_patterns_payload
        ):
            raise ConfigurationError(
                "QUERY_PROTECTED_ENTITY_PATTERNS must be a JSON array of regex strings"
            )
        try:
            for pattern in protected_patterns_payload:
                re.compile(pattern)
        except re.error as exc:
            raise ConfigurationError(
                "QUERY_PROTECTED_ENTITY_PATTERNS contains an invalid regex"
            ) from exc
        product_types_raw = get("PRODUCT_TYPES") or ""
        product_types = frozenset(
            item.strip() for item in product_types_raw.split(",") if item.strip()
        )
        return cls(
            elasticsearch_url=elasticsearch_url,
            elasticsearch_index=get("ELASTICSEARCH_INDEX", "ch04-rag-shipments") or "",
            elasticsearch_username=elasticsearch_username,
            elasticsearch_password=elasticsearch_password,
            elasticsearch_request_timeout=int(get("ELASTICSEARCH_REQUEST_TIMEOUT", "30") or "30"),
            elasticsearch_max_retries=int(get("ELASTICSEARCH_MAX_RETRIES", "3") or "3"),
            embedding_model_id=get("EMBEDDING_MODEL_ID", "qwen3.7-text-embedding") or "",
            reranker_model_id=get("RERANKER_MODEL_ID", "qwen3-rerank") or "",
            llm_api_key=get("LLM_API_KEY"),
            llm_base_url=get("LLM_BASE_URL"),
            llm_model_id=get("LLM_MODEL_ID"),
            llm_remote_enabled=(get("LLM_REMOTE_ENABLED", "false") or "false").lower()
            in {"1", "true", "yes"},
            embedding_dimensions=int(get("EMBEDDING_DIMENSIONS", "1024") or "1024"),
            embedding_normalization=get("EMBEDDING_NORMALIZATION", "none") or "none",
            query_protected_entity_patterns=tuple(protected_patterns_payload),
            product_types=product_types,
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

    def require_bailian_models(self) -> None:
        missing = [
            name
            for name, value in {
                "LLM_API_KEY": self.llm_api_key,
                "LLM_BASE_URL": self.llm_base_url,
            }.items()
            if not value
        ]
        if missing:
            raise ConfigurationError(
                "Alibaba Cloud Bailian embedding and reranker are not configured: "
                + ", ".join(missing)
            )
        if not (self.llm_base_url or "").rstrip("/").endswith("/compatible-mode/v1"):
            raise ConfigurationError(
                "LLM_BASE_URL must be the Bailian compatible-mode base URL ending in "
                "/compatible-mode/v1"
            )
