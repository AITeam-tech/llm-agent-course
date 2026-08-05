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
