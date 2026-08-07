import pytest

from short_memory_demos.config import load_postgres_settings, load_settings


def test_missing_qwen_key_fails_configuration(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY")

    with pytest.raises(RuntimeError, match="DASHSCOPE_API_KEY"):
        load_settings()


def test_missing_postgres_credentials_fail_configuration(monkeypatch):
    monkeypatch.delenv("POSTGRES_DB", raising=False)
    monkeypatch.delenv("POSTGRES_USER", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

    with pytest.raises(
        RuntimeError, match="POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD"
    ):
        load_postgres_settings()


def test_postgres_connection_string_preserves_special_password(monkeypatch):
    monkeypatch.setenv("POSTGRES_USER", "course_user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "demo=secret+value")
    monkeypatch.setenv("POSTGRES_DB", "course_memory")

    connection_string = load_postgres_settings().connection_string

    assert "user=course_user" in connection_string
    assert "password=demo=secret+value" in connection_string
    assert "dbname=course_memory" in connection_string
    assert "sslmode=prefer" in connection_string
