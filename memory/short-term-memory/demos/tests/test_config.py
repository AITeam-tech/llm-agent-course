import pytest

from short_memory_demos.config import load_settings


def test_missing_qwen_key_fails_configuration(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY")

    with pytest.raises(RuntimeError, match="DASHSCOPE_API_KEY"):
        load_settings()
