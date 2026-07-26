from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


SERVICE_ROOT = Path(__file__).resolve().parents[1]


def test_streamable_http_query_logs_returns_log_rows(tmp_path):
    upstream_port = _free_port()
    domain_port = _free_port()
    package_path = str(SERVICE_ROOT / "src")
    empty_environment_file = tmp_path / "empty.env"
    empty_environment_file.touch()
    base_environment = {
        **os.environ,
        "PYTHONPATH": package_path + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    upstream = _start(
        "tests.fake_observability_server",
        {
            **base_environment,
            "FAKE_OBSERVABILITY_MCP_PORT": str(upstream_port),
        },
    )
    domain = _start(
        "support_domain_mcp",
        {
            **base_environment,
            "SUPPORT_DOMAIN_MCP_HOST": "127.0.0.1",
            "SUPPORT_DOMAIN_MCP_PORT": str(domain_port),
            "SUPPORT_DOMAIN_MCP_ENV_FILE": str(empty_environment_file),
            "UPSTREAM_OBSERVABILITY_MCP_URL": f"http://127.0.0.1:{upstream_port}/streamhttp",
            "SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS": json.dumps(
                [{"region_id": "cn-beijing", "project": "demo", "logstores": ["app"]}]
            ),
        },
    )
    try:
        _wait_for_health(f"http://127.0.0.1:{upstream_port}/healthz")
        _wait_for_health(f"http://127.0.0.1:{domain_port}/healthz")
        result, tool_names = asyncio.run(
            _call_search_logs(f"http://127.0.0.1:{domain_port}/mcp")
        )
    finally:
        _stop(domain)
        _stop(upstream)

    assert tool_names == {"search_logs"}
    assert result["error"] is False
    assert result["data"][0]["content"] == "[ERROR] ERROR-TK1002"
    assert result["data"][0]["region"] == "cn-beijing"


def test_streamable_http_query_logs_calls_stdio_observability_server(tmp_path):
    domain_port = _free_port()
    package_path = str(SERVICE_ROOT / "src")
    empty_environment_file = tmp_path / "empty.env"
    empty_environment_file.touch()
    domain = _start(
        "support_domain_mcp",
        {
            **os.environ,
            "PYTHONPATH": package_path + os.pathsep + os.environ.get("PYTHONPATH", ""),
            "SUPPORT_DOMAIN_MCP_HOST": "127.0.0.1",
            "SUPPORT_DOMAIN_MCP_PORT": str(domain_port),
            "SUPPORT_DOMAIN_MCP_ENV_FILE": str(empty_environment_file),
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
        result, tool_names = asyncio.run(
            _call_search_logs(f"http://127.0.0.1:{domain_port}/mcp")
        )
    finally:
        _stop(domain)

    assert tool_names == {"search_logs"}
    assert result["error"] is False
    assert result["data"][0]["content"] == "[ERROR] ERROR-TK1002"


async def _call_search_logs(url: str) -> tuple[dict[str, object], set[str]]:
    async with httpx.AsyncClient(timeout=httpx.Timeout(10)) as http_client:
        async with streamable_http_client(url, http_client=http_client) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = await session.list_tools()
                result = await session.call_tool(
                    "search_logs",
                    {
                        "region_id": "cn-beijing",
                        "project": "demo",
                        "logstore": "app",
                        "query": "ERROR-TK1002",
                        "from_time": "2026-07-25T00:00:00Z",
                        "to_time": "2026-07-25T01:00:00Z",
                        "limit": 20,
                    },
                )
    assert result.isError is False
    assert isinstance(result.structuredContent, dict)
    return result.structuredContent, {tool.name for tool in tools.tools}


def _start(module: str, environment: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", module],
        cwd=SERVICE_ROOT,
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
