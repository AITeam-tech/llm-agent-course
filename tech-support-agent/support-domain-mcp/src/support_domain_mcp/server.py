from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import ServiceSettings
from .upstream import UpstreamObservabilityClient, UpstreamObservabilityError


class LogSearchService:
    def __init__(
        self,
        settings: ServiceSettings,
        upstream_client: UpstreamObservabilityClient | None = None,
    ):
        self.settings = settings
        self.upstream_client = upstream_client or (
            UpstreamObservabilityClient(
                settings.upstream,
                timeout_seconds=settings.request_timeout_seconds,
            )
            if settings.upstream
            else None
        )

    async def search_logs(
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
        invalid_message = self._validate_request(
            region_id=region_id,
            project=project,
            logstore=logstore,
            query=query,
            from_time=from_time,
            to_time=to_time,
            limit=limit,
        )
        if invalid_message:
            return _error_payload(invalid_message)
        if self.upstream_client is None:
            return _error_payload("Observability MCP upstream is not configured.")
        try:
            return await self.upstream_client.execute_sql(
                region_id=region_id,
                project=project,
                logstore=logstore,
                query=query,
                from_time=from_time,
                to_time=to_time,
                limit=limit,
            )
        except UpstreamObservabilityError:
            return _error_payload("Observability MCP query failed.")

    def _validate_request(
        self,
        *,
        region_id: str,
        project: str,
        logstore: str,
        query: str,
        from_time: str,
        to_time: str,
        limit: int,
    ) -> str | None:
        if not all(isinstance(value, str) and value.strip() for value in (
            region_id,
            project,
            logstore,
            query,
            from_time,
            to_time,
        )):
            return "region_id, project, logstore, query, from_time, and to_time are required."
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= self.settings.max_log_rows:
            return f"limit must be between 1 and {self.settings.max_log_rows}."
        if not any(
            target.matches(region_id=region_id, project=project, logstore=logstore)
            for target in self.settings.allowed_log_targets
        ):
            return "The requested log target is not allowed."
        try:
            start = _parse_time(from_time)
            end = _parse_time(to_time)
        except ValueError:
            return "from_time and to_time must be ISO-8601 timestamps or Unix epoch seconds."
        if end <= start:
            return "to_time must be later than from_time."
        if (end - start).total_seconds() > self.settings.max_window_hours * 3600:
            return f"The query window must not exceed {self.settings.max_window_hours} hours."
        return None


def create_mcp_server(
    settings: ServiceSettings | None = None,
    upstream_client: UpstreamObservabilityClient | None = None,
) -> FastMCP:
    resolved_settings = settings or ServiceSettings.from_environment()
    service = LogSearchService(resolved_settings, upstream_client)
    mcp = FastMCP(
        "support-domain-mcp",
        instructions="Technical-support domain tools. Log queries are target- and budget-restricted.",
        host=resolved_settings.host,
        port=resolved_settings.port,
        streamable_http_path="/mcp",
        stateless_http=True,
    )

    @mcp.tool(
        name="search_logs",
        description="Query an approved SLS Logstore within a bounded time window.",
        structured_output=True,
    )
    async def search_logs(
        region_id: str,
        project: str,
        logstore: str,
        query: str,
        from_time: str,
        to_time: str,
        limit: int,
    ) -> dict[str, Any]:
        return await service.search_logs(
            region_id=region_id,
            project=project,
            logstore=logstore,
            query=query,
            from_time=from_time,
            to_time=to_time,
            limit=limit,
        )

    @mcp.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "support-domain-mcp"})

    return mcp


def main() -> None:
    create_mcp_server().run(transport="streamable-http")


def _parse_time(value: str) -> datetime:
    normalized = value.strip()
    if normalized.isdigit():
        return datetime.fromtimestamp(int(normalized), tz=timezone.utc)
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError("timezone required")
    return parsed.astimezone(timezone.utc)


def _error_payload(message: str) -> dict[str, Any]:
    return {"data": [], "error": True, "message": message}
