from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.request import urlopen

from tech_support_agent.log_mcp import LogMCPService


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUPPORT_MCP_ROOT = PROJECT_ROOT / "support-domain-mcp"


def test_agent_log_mcp_client_queries_streamable_http_domain_service(tmp_path):
    domain_port = _free_port()
    empty_environment_file = tmp_path / "empty.env"
    empty_environment_file.touch()
    inherited_site_packages = [
        path for path in sys.path if "site-packages" in path and Path(path).is_dir()
    ]
    module_path = os.pathsep.join(
        [
            str(SUPPORT_MCP_ROOT / "src"),
            str(SUPPORT_MCP_ROOT),
            *inherited_site_packages,
            os.environ.get("PYTHONPATH", ""),
        ]
    )
    common_environment = {**os.environ, "PYTHONPATH": module_path}
    domain = _start(
        "support_domain_mcp",
        {
            **common_environment,
            "SUPPORT_DOMAIN_MCP_ENV_FILE": str(empty_environment_file),
            "SUPPORT_DOMAIN_MCP_HOST": "127.0.0.1",
            "SUPPORT_DOMAIN_MCP_PORT": str(domain_port),
            "UPSTREAM_OBSERVABILITY_MCP_TRANSPORT": "stdio",
            "UPSTREAM_OBSERVABILITY_MCP_COMMAND": sys.executable,
            "UPSTREAM_OBSERVABILITY_MCP_ARGS": json.dumps(
                ["-m", "tests.fake_observability_stdio_server"]
            ),
            "ALIBABA_CLOUD_ACCESS_KEY_ID": "test-access-key-id",
            "ALIBABA_CLOUD_ACCESS_KEY_SECRET": "test-access-key-secret",
            "SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS": json.dumps(
                [{"region_id": "cn-beijing", "project": "demo", "logstores": ["app"]}]
            ),
        },
    )
    try:
        _wait_for_health(f"http://127.0.0.1:{domain_port}/healthz")
        service = LogMCPService(
            SimpleNamespace(
                log_mcp_enabled=True,
                log_mcp_url=f"http://127.0.0.1:{domain_port}/mcp",
                log_mcp_server_name="support-domain-mcp",
                log_mcp_request_timeout_seconds=10,
            )
        )
        end = datetime.now(UTC)
        result = service.search_logs(
            region_id="cn-beijing",
            project="demo",
            logstores=["app"],
            query_plan_id="streamable-http-e2e",
            query_phrases=["ERROR-TK1002"],
            start=end - timedelta(hours=1),
            end=end,
            ticket_id=None,
            request_id=None,
            limit=20,
        )
    finally:
        _stop(domain)

    assert len(result.hits) == 1
    assert "ERROR-TK1002" in result.hits[0].message
    assert result.hits[0].project == "demo"
    assert result.hits[0].logstore == "app"


def _start(module: str, environment: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", module],
        cwd=SUPPORT_MCP_ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _wait_for_health(url: str, timeout_seconds: float = 10) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as response:  # nosec B310 - local test server
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"Service did not become healthy: {url}")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _stop(process: subprocess.Popen[str]) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
