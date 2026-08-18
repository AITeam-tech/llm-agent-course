from pathlib import Path

import pytest

from long_term_memory_demo.config import ConfigurationError, Settings

REQUIRED = {
    "LLM_API_KEY": "test-key",
    "LLM_BASE_URL": "https://example.test/compatible-mode/v1",
    "LLM_MODEL_ID": "qwen-plus",
    "LLM_REQUEST_TIMEOUT": "60",
    "ELASTICSEARCH_URL": "http://es.example.test:9200",
    "ELASTICSEARCH_USERNAME": "course",
    "ELASTICSEARCH_PASSWORD": "demo=secret+value",
    "ELASTICSEARCH_INDEX": "long-term-memory-v1",
    "ELASTICSEARCH_REQUEST_TIMEOUT": "30",
    "ELASTICSEARCH_MAX_RETRIES": "3",
    "ELASTICSEARCH_VERIFY_CERTS": "false",
    "EMBEDDING_MODEL_ID": "qwen3.7-text-embedding",
    "EMBEDDING_DIMENSIONS": "1024",
    "POSTGRES_HOST": "postgres.example.test",
    "POSTGRES_PORT": "5432",
    "POSTGRES_DB": "course_memory",
    "POSTGRES_USER": "course_user",
    "POSTGRES_PASSWORD": "db=secret+value",
    "POSTGRES_SSLMODE": "prefer",
    "MEMORY_TOP_K": "3",
    "MEMORY_CANDIDATE_LIMIT": "20",
    "MEMORY_SCORE_THRESHOLD": "0.7",
    "MEMORY_HISTORY_DB": ".data/mem0-history.db",
}


def _configure(monkeypatch) -> None:
    for key, value in REQUIRED.items():
        monkeypatch.setenv(key, value)


def test_load_settings_and_preserve_special_passwords(monkeypatch, tmp_path: Path):
    _configure(monkeypatch)

    settings = Settings.from_env(root=tmp_path)

    assert settings.embedding_dimensions == 1024
    assert "password=db=secret+value" in settings.postgres_connection_string
    assert settings.memory_history_db == tmp_path / ".data/mem0-history.db"


def test_missing_runtime_configuration_fails(monkeypatch, tmp_path: Path):
    _configure(monkeypatch)
    monkeypatch.delenv("LLM_API_KEY")

    with pytest.raises(ConfigurationError, match="LLM_API_KEY"):
        Settings.from_env(root=tmp_path)


def test_embedding_dimensions_are_fixed(monkeypatch, tmp_path: Path):
    _configure(monkeypatch)
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1536")

    with pytest.raises(ConfigurationError, match="must be 1024"):
        Settings.from_env(root=tmp_path)


def test_placeholder_configuration_fails(monkeypatch, tmp_path: Path):
    _configure(monkeypatch)
    monkeypatch.setenv("POSTGRES_HOST", "__SET_LOCALLY__")

    with pytest.raises(ConfigurationError, match="POSTGRES_HOST"):
        Settings.from_env(root=tmp_path)
