from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values
from psycopg.conninfo import make_conninfo


class ConfigurationError(RuntimeError):
    """Raised when the runtime configuration is incomplete or inconsistent."""


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _as_bool(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"Invalid boolean value: {value}")


@dataclass(frozen=True)
class Settings:
    llm_api_key: str
    llm_base_url: str
    llm_model_id: str
    llm_request_timeout: float
    elasticsearch_url: str
    elasticsearch_username: str
    elasticsearch_password: str
    elasticsearch_index: str
    elasticsearch_request_timeout: float
    elasticsearch_max_retries: int
    elasticsearch_verify_certs: bool
    embedding_model_id: str
    embedding_dimensions: int
    postgres_connection_string: str
    memory_top_k: int
    memory_candidate_limit: int
    memory_score_threshold: float
    memory_history_db: Path

    @classmethod
    def from_env(cls, *, root: Path | None = None) -> Settings:
        resolved_root = root or project_root()
        local_values = dotenv_values(resolved_root / ".env")
        values = {**local_values, **os.environ}

        def get(name: str) -> str | None:
            raw = values.get(name)
            if raw is None:
                return None
            value = str(raw).strip()
            return value or None

        required_names = (
            "LLM_API_KEY",
            "LLM_BASE_URL",
            "LLM_MODEL_ID",
            "LLM_REQUEST_TIMEOUT",
            "ELASTICSEARCH_URL",
            "ELASTICSEARCH_USERNAME",
            "ELASTICSEARCH_PASSWORD",
            "ELASTICSEARCH_INDEX",
            "ELASTICSEARCH_REQUEST_TIMEOUT",
            "ELASTICSEARCH_MAX_RETRIES",
            "ELASTICSEARCH_VERIFY_CERTS",
            "EMBEDDING_MODEL_ID",
            "EMBEDDING_DIMENSIONS",
            "POSTGRES_HOST",
            "POSTGRES_PORT",
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
            "POSTGRES_SSLMODE",
            "MEMORY_TOP_K",
            "MEMORY_CANDIDATE_LIMIT",
            "MEMORY_SCORE_THRESHOLD",
            "MEMORY_HISTORY_DB",
        )
        required = {name: get(name) for name in required_names}
        missing = [name for name, value in required.items() if not value]
        placeholders = [
            name
            for name, value in required.items()
            if value and value.startswith("__") and value.endswith("__")
        ]
        missing.extend(placeholders)
        if missing:
            raise ConfigurationError(
                "Missing or placeholder environment variables: " + ", ".join(missing)
            )

        embedding_dimensions = int(required["EMBEDDING_DIMENSIONS"] or "")
        if embedding_dimensions != 1024:
            raise ConfigurationError(
                "EMBEDDING_DIMENSIONS must be 1024 for long-term-memory-v1"
            )

        memory_top_k = int(required["MEMORY_TOP_K"] or "")
        candidate_limit = int(required["MEMORY_CANDIDATE_LIMIT"] or "")
        threshold = float(required["MEMORY_SCORE_THRESHOLD"] or "")
        if memory_top_k < 1 or candidate_limit < memory_top_k:
            raise ConfigurationError(
                "MEMORY_CANDIDATE_LIMIT must be greater than or equal to MEMORY_TOP_K"
            )
        if not 0 <= threshold <= 2:
            raise ConfigurationError("MEMORY_SCORE_THRESHOLD must be between 0 and 2")

        history_value = required["MEMORY_HISTORY_DB"] or ""
        history_path = Path(history_value)
        if not history_path.is_absolute():
            history_path = resolved_root / history_path

        postgres_connection_string = make_conninfo(
            host=required["POSTGRES_HOST"],
            port=required["POSTGRES_PORT"],
            dbname=required["POSTGRES_DB"],
            user=required["POSTGRES_USER"],
            password=required["POSTGRES_PASSWORD"],
            sslmode=required["POSTGRES_SSLMODE"],
        )

        return cls(
            llm_api_key=required["LLM_API_KEY"] or "",
            llm_base_url=required["LLM_BASE_URL"] or "",
            llm_model_id=required["LLM_MODEL_ID"] or "",
            llm_request_timeout=float(required["LLM_REQUEST_TIMEOUT"] or ""),
            elasticsearch_url=required["ELASTICSEARCH_URL"] or "",
            elasticsearch_username=required["ELASTICSEARCH_USERNAME"] or "",
            elasticsearch_password=required["ELASTICSEARCH_PASSWORD"] or "",
            elasticsearch_index=required["ELASTICSEARCH_INDEX"] or "",
            elasticsearch_request_timeout=float(
                required["ELASTICSEARCH_REQUEST_TIMEOUT"] or ""
            ),
            elasticsearch_max_retries=int(required["ELASTICSEARCH_MAX_RETRIES"] or ""),
            elasticsearch_verify_certs=_as_bool(
                required["ELASTICSEARCH_VERIFY_CERTS"] or ""
            ),
            embedding_model_id=required["EMBEDDING_MODEL_ID"] or "",
            embedding_dimensions=embedding_dimensions,
            postgres_connection_string=postgres_connection_string,
            memory_top_k=memory_top_k,
            memory_candidate_limit=candidate_limit,
            memory_score_threshold=threshold,
            memory_history_db=history_path,
        )
