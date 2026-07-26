from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, get_default_environment, stdio_client
from mcp.client.streamable_http import streamable_http_client

from .config import UpstreamMCPSettings


class UpstreamObservabilityError(RuntimeError):
    pass


class UpstreamObservabilityClient:
    def __init__(self, settings: UpstreamMCPSettings, *, timeout_seconds: float):
        self.settings = settings
        self.timeout_seconds = timeout_seconds

    async def execute_sql(
        self,
        *,
        region_id: str,
        project: str,
        logstore: str,
        query: str,
        from_time: str,
        to_time: str,
        limit: int,
    ) -> dict[str, Any]:
        try:
            async with asyncio.timeout(self.timeout_seconds):
                if self.settings.transport == "streamable_http":
                    result = await self._call_over_streamable_http(
                        region_id=region_id,
                        project=project,
                        logstore=logstore,
                        query=query,
                        from_time=from_time,
                        to_time=to_time,
                        limit=limit,
                    )
                else:
                    result = await self._call_over_stdio(
                        region_id=region_id,
                        project=project,
                        logstore=logstore,
                        query=query,
                        from_time=from_time,
                        to_time=to_time,
                        limit=limit,
                    )
        except UpstreamObservabilityError:
            raise
        except Exception as exc:
            raise UpstreamObservabilityError("Official Observability MCP is unavailable.") from exc

        if result.isError:
            raise UpstreamObservabilityError(_tool_error_message(result.content))
        payload = _payload_from_result(result.structuredContent, result.content)
        if payload.get("error"):
            raise UpstreamObservabilityError(str(payload.get("message") or "SLS query failed."))
        return payload

    async def _call_over_streamable_http(self, **arguments: Any) -> Any:
        if not self.settings.url:  # Defensive guard for invalid direct construction.
            raise UpstreamObservabilityError("Official Observability MCP URL is missing.")
        async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds)) as http_client:
            async with streamable_http_client(
                self.settings.url,
                http_client=http_client,
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    return await _call_execute_sql(session, **arguments)

    async def _call_over_stdio(self, **arguments: Any) -> Any:
        if not self.settings.command:  # Defensive guard for invalid direct construction.
            raise UpstreamObservabilityError("Official Observability MCP command is missing.")
        environment = get_default_environment()
        if python_path := os.environ.get("PYTHONPATH"):
            environment["PYTHONPATH"] = python_path
        environment.update(self.settings.environment)
        server = StdioServerParameters(
            command=self.settings.command,
            args=list(self.settings.args),
            env=environment,
        )
        async with stdio_client(server) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                return await _call_execute_sql(session, **arguments)


async def _call_execute_sql(session: ClientSession, **arguments: Any) -> Any:
    await session.initialize()
    tools = await session.list_tools()
    if "sls_execute_sql" not in {tool.name for tool in tools.tools}:
        raise UpstreamObservabilityError("Official Observability MCP does not expose sls_execute_sql.")
    return await session.call_tool(
        "sls_execute_sql",
        {
            "regionId": arguments["region_id"],
            "project": arguments["project"],
            "logStore": arguments["logstore"],
            "query": arguments["query"],
            "from_time": arguments["from_time"],
            "to_time": arguments["to_time"],
            "limit": arguments["limit"],
        },
    )


def _payload_from_result(structured_content: dict[str, Any] | None, content: list[Any]) -> dict[str, Any]:
    if isinstance(structured_content, dict):
        return structured_content
    text_parts = [
        item.text
        for item in content
        if getattr(item, "type", None) == "text" and isinstance(getattr(item, "text", None), str)
    ]
    raw_text = "\n".join(text_parts).strip()
    if not raw_text:
        raise UpstreamObservabilityError("Official Observability MCP returned no data.")
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise UpstreamObservabilityError("Official Observability MCP returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise UpstreamObservabilityError("Official Observability MCP returned an invalid response.")
    return payload


def _tool_error_message(content: list[Any]) -> str:
    text_parts = [
        item.text
        for item in content
        if getattr(item, "type", None) == "text" and isinstance(getattr(item, "text", None), str)
    ]
    return " ".join(text_parts).strip() or "Official Observability MCP rejected the request."
