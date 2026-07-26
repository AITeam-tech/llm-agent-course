from __future__ import annotations

import asyncio
import json
from pathlib import Path

from support_domain_mcp.config import ServiceConfigError, ServiceSettings
from support_domain_mcp.server import LogSearchService


class FakeUpstreamClient:
    def __init__(self):
        self.arguments: dict[str, object] | None = None

    async def execute_sql(self, **arguments):
        self.arguments = arguments
        return {"data": [{"content": "[ERROR] request failed"}], "error": False, "message": "success"}


def _settings() -> ServiceSettings:
    return ServiceSettings.from_environment(
        {
            "SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS": json.dumps(
                [{"region_id": "cn-beijing", "project": "demo", "logstores": ["app"]}]
            ),
            "SUPPORT_DOMAIN_MCP_MAX_WINDOW_HOURS": "24",
            "SUPPORT_DOMAIN_MCP_MAX_LOG_ROWS": "100",
        },
        project_root=Path("/tmp/support-domain-mcp-tests"),
    )


def test_search_logs_forwards_only_an_allowed_bounded_request():
    upstream = FakeUpstreamClient()
    service = LogSearchService(_settings(), upstream_client=upstream)

    result = asyncio.run(
        service.search_logs(
            region_id="cn-beijing",
            project="demo",
            logstore="app",
            query="ERROR-TK1002",
            from_time="2026-07-25T00:00:00Z",
            to_time="2026-07-25T01:00:00Z",
            limit=20,
        )
    )

    assert result["error"] is False
    assert upstream.arguments == {
        "region_id": "cn-beijing",
        "project": "demo",
        "logstore": "app",
        "query": "ERROR-TK1002",
        "from_time": "2026-07-25T00:00:00Z",
        "to_time": "2026-07-25T01:00:00Z",
        "limit": 20,
    }


def test_search_logs_rejects_unapproved_logstore_without_calling_upstream():
    upstream = FakeUpstreamClient()
    service = LogSearchService(_settings(), upstream_client=upstream)

    result = asyncio.run(
        service.search_logs(
            region_id="cn-beijing",
            project="demo",
            logstore="secret",
            query="ERROR",
            from_time="2026-07-25T00:00:00Z",
            to_time="2026-07-25T01:00:00Z",
            limit=20,
        )
    )

    assert result == {"data": [], "error": True, "message": "The requested log target is not allowed."}
    assert upstream.arguments is None


def test_invalid_target_configuration_is_rejected():
    try:
        ServiceSettings.from_environment(
            {"SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS": "{}"},
            project_root=Path("/tmp/support-domain-mcp-tests"),
        )
    except ServiceConfigError as exc:
        assert "JSON array" in str(exc)
    else:  # pragma: no cover - assertion branch
        raise AssertionError("Invalid allowed-target configuration must fail.")


def test_stdio_upstream_configuration_scopes_access_keys_to_official_child():
    settings = ServiceSettings.from_environment(
        {
            "UPSTREAM_OBSERVABILITY_MCP_TRANSPORT": "stdio",
            "UPSTREAM_OBSERVABILITY_MCP_COMMAND": "/opt/official-mcp",
            "UPSTREAM_OBSERVABILITY_MCP_ARGS": '["start", "--stdio"]',
            "ALIBABA_CLOUD_ACCESS_KEY_ID": "test-access-key-id",
            "ALIBABA_CLOUD_ACCESS_KEY_SECRET": "test-access-key-secret",
            "SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS": "[]",
        },
        project_root=Path("/tmp/support-domain-mcp-tests"),
    )

    assert settings.upstream is not None
    assert settings.upstream.transport == "stdio"
    assert settings.upstream.command == "/opt/official-mcp"
    assert settings.upstream.args == ("start", "--stdio")
    assert settings.upstream.environment == {
        "ALIBABA_CLOUD_ACCESS_KEY_ID": "test-access-key-id",
        "ALIBABA_CLOUD_ACCESS_KEY_SECRET": "test-access-key-secret",
    }
