from __future__ import annotations

import pytest

from ch04_rag.config import ConfigurationError, Settings


def _set_serverless_env(monkeypatch, *, url: str = "https://example.test"):
    monkeypatch.setenv("ELASTICSEARCH_URL", url)
    monkeypatch.setenv("ELASTICSEARCH_USERNAME", "serverless-user")
    monkeypatch.setenv("ELASTICSEARCH_PASSWORD", "serverless-password")


def test_settings_support_serverless_basic_auth(tmp_path, monkeypatch):
    _set_serverless_env(monkeypatch)

    settings = Settings.from_env(root=tmp_path)

    assert settings.elasticsearch_url == "https://example.test"
    assert settings.elasticsearch_username == "serverless-user"
    assert settings.elasticsearch_password == "serverless-password"
    assert settings.elasticsearch_request_timeout == 30


def test_settings_reject_missing_serverless_password(tmp_path, monkeypatch):
    _set_serverless_env(monkeypatch)
    monkeypatch.delenv("ELASTICSEARCH_PASSWORD", raising=False)
    with pytest.raises(ConfigurationError, match="are required"):
        Settings.from_env(root=tmp_path)


def test_settings_defaults_to_bailian_models_and_1024_dimensions(tmp_path, monkeypatch):
    _set_serverless_env(monkeypatch)

    settings = Settings.from_env(root=tmp_path)

    assert settings.embedding_model_id == "qwen3.7-text-embedding"
    assert settings.reranker_model_id == "qwen3-rerank"
    assert settings.embedding_dimensions == 1024
    assert settings.embedding_normalization == "none"


def test_settings_loads_query_entity_patterns_and_product_registry(tmp_path, monkeypatch):
    _set_serverless_env(monkeypatch)
    monkeypatch.setenv(
        "QUERY_PROTECTED_ENTITY_PATTERNS",
        '["ORD-\\\\d+", "SKU-\\\\d+"]',
    )
    monkeypatch.setenv("PRODUCT_TYPES", "presale, custom, digital")
    monkeypatch.setenv("EMBEDDING_NORMALIZATION", "l2")

    settings = Settings.from_env(root=tmp_path)

    assert settings.query_protected_entity_patterns == (r"ORD-\d+", r"SKU-\d+")
    assert settings.product_types == frozenset({"presale", "custom", "digital"})
    assert settings.embedding_normalization == "l2"


def test_settings_reject_invalid_query_entity_pattern_config(tmp_path, monkeypatch):
    _set_serverless_env(monkeypatch)
    monkeypatch.setenv("QUERY_PROTECTED_ENTITY_PATTERNS", '["["]')

    with pytest.raises(ConfigurationError, match="invalid regex"):
        Settings.from_env(root=tmp_path)
