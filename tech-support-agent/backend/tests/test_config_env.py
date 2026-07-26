from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from tech_support_agent.config import ConfigError, Settings


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _write_env(path: Path, *, llm_api_key: str = "env-file-key") -> None:
    path.write_text(
        "\n".join(
            [
                f"LLM_API_KEY={llm_api_key}",
                "CODE_ROOT=/tmp/code-root-from-env",
                "DATA_DIR=backend/data",
                "SQLITE_PATH=backend/data/agent.db",
                "CHECKPOINT_PATH=backend/data/checkpoints.db",
                "LLM_API_PROVIDER=test-provider",
                "LLM_MODEL_ID=test-model",
                "LLM_BASE_URL=https://example.test/v1",
                "LLM_REMOTE_ENABLED=false",
                "ELASTICSEARCH_URL=http://fake-es.local:9200",
                "ELASTICSEARCH_USERNAME=",
                "ELASTICSEARCH_PASSWORD=",
                "LOG_MCP_ENABLED=true",
                "LOG_MCP_SERVER_NAME=test-log-mcp",
                "LOG_MCP_URL=http://log-mcp-from-env.local/mcp",
                "LOG_MCP_REQUEST_TIMEOUT_SECONDS=20",
                "TABLESTORE_ACCESS_KEY_ID=test-access-key-id",
                "TABLESTORE_ACCESS_KEY_SECRET=test-access-key-secret",
                "TABLESTORE_OTS_ENDPOINT=https://test.cn-beijing.ots.aliyuncs.com",
                "TABLESTORE_INSTANCE_NAME=test-instance",
                "MEMORY_ENABLED=false",
                "MEMORY_STORE_NAME=test_memory_store",
                "MEMORY_APP_ID=test-agent",
                "MEMORY_TENANT_ID=test-tenant",
                "MEMORY_AGENT_ID=test_agent",
                "DEFAULT_PROJECT_KEY=demo-project",
                "DEPLOYMENT_ENV=test",
                "DEFAULT_LOG_REGION_ID=test-region",
                "DEFAULT_LOG_PROJECT=demo-log-project",
                "LOGSTORE_MAIN=demo-service",
                "LOGSTORE_MQ=demo-service-mq",
                "LOGSTORE_SCHEDULE=demo-service-schedule",
            ]
        ),
        encoding="utf-8",
    )


def _prepare_project(tmp_path: Path) -> tuple[Path, Path]:
    project_root = tmp_path / "project"
    backend_root = project_root / "backend"
    config_path = project_root / "config" / "application.yml"
    backend_root.mkdir(parents=True)
    config_path.parent.mkdir()
    shutil.copy(PROJECT_ROOT / "config" / "application.yml", config_path)
    return backend_root, config_path


def test_settings_loads_root_env_before_pydantic_validation(tmp_path, monkeypatch):
    backend_root, config_path = _prepare_project(tmp_path)
    _write_env(backend_root.parent / ".env")
    for name in (
        "LLM_API_KEY",
        "CODE_ROOT",
        "DATA_DIR",
        "SQLITE_PATH",
        "CHECKPOINT_PATH",
        "LOG_MCP_ENABLED",
        "LOG_MCP_URL",
        "TABLESTORE_ACCESS_KEY_ID",
        "TABLESTORE_ACCESS_KEY_SECRET",
        "TABLESTORE_OTS_ENDPOINT",
        "TABLESTORE_INSTANCE_NAME",
        "MEMORY_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings.from_yaml(base_dir=backend_root, config_path=config_path)

    assert settings.llm.api_key == "env-file-key"
    assert settings.code_root == Path("/tmp/code-root-from-env").resolve()
    assert settings.memory.enabled is False
    assert settings.log_mcp_enabled is True
    assert settings.log_mcp_url == "http://log-mcp-from-env.local/mcp"


def test_log_mcp_defaults_to_disabled_when_new_variables_are_absent(tmp_path, monkeypatch):
    backend_root, config_path = _prepare_project(tmp_path)
    _write_env(backend_root.parent / ".env")
    for name in (
        "LOG_MCP_ENABLED",
        "LOG_MCP_SERVER_NAME",
        "LOG_MCP_URL",
        "LOG_MCP_REQUEST_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    (backend_root.parent / ".env").write_text(
        (backend_root.parent / ".env").read_text(encoding="utf-8")
        .replace("LOG_MCP_ENABLED=true\n", "")
        .replace("LOG_MCP_SERVER_NAME=test-log-mcp\n", "")
        .replace("LOG_MCP_URL=http://log-mcp-from-env.local/mcp\n", "")
        .replace("LOG_MCP_REQUEST_TIMEOUT_SECONDS=20\n", ""),
        encoding="utf-8",
    )

    settings = Settings.from_yaml(base_dir=backend_root, config_path=config_path)

    assert settings.log_mcp_enabled is False
    assert settings.log_mcp_url is None


def test_process_environment_overrides_root_env(tmp_path, monkeypatch):
    backend_root, config_path = _prepare_project(tmp_path)
    _write_env(backend_root.parent / ".env", llm_api_key="env-file-key")
    monkeypatch.setenv("LLM_API_KEY", "process-key")

    settings = Settings.from_yaml(base_dir=backend_root, config_path=config_path)

    assert settings.llm.api_key == "process-key"


def test_process_environment_can_disable_elasticsearch(tmp_path, monkeypatch):
    backend_root, config_path = _prepare_project(tmp_path)
    _write_env(backend_root.parent / ".env")
    monkeypatch.setenv("ELASTICSEARCH_URL", "")

    settings = Settings.from_yaml(base_dir=backend_root, config_path=config_path)

    assert settings.elasticsearch_url == ""


def test_missing_placeholder_variable_fails_before_pydantic_validation(tmp_path, monkeypatch):
    backend_root, config_path = _prepare_project(tmp_path)
    (backend_root.parent / ".env").write_text("LLM_API_KEY=only-one-value\n", encoding="utf-8")
    monkeypatch.delenv("CODE_ROOT", raising=False)

    with pytest.raises(ConfigError, match="CODE_ROOT"):
        Settings.from_yaml(base_dir=backend_root, config_path=config_path)
