from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
import asyncio
import json
import re
import threading

import anyio
from langchain_mcp_adapters.client import MultiServerMCPClient

from .config import Settings


@dataclass(frozen=True)
class LogSearchHit:
    project: str
    logstore: str
    query_template_id: str
    ticket_id: str | None
    request_id: str | None
    level: str
    message: str
    error_code: str | None
    payload: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class LogSearchAttempt:
    logstore: str
    query_phrase: str
    query: str
    from_time: str
    to_time: str
    total: int


@dataclass(frozen=True)
class LogSearchResult:
    hits: list[LogSearchHit]
    attempts: list[LogSearchAttempt]
    used_logstore: str | None
    used_query_phrase: str | None
    used_query: str | None
    used_window: tuple[str, str] | None


@dataclass(frozen=True)
class MCPServerConfig:
    url: str


class LogMCPDisabledError(RuntimeError):
    pass


class CodexMCPToolClient:
    def __init__(
        self,
        server_name: str,
        server_config: MCPServerConfig,
        timeout_seconds: float,
    ):
        self.server_name = server_name
        self.server_config = server_config
        self.timeout_seconds = timeout_seconds
        server_definition: dict[str, Any] = {
            "transport": "streamable_http",
            "url": server_config.url,
            "timeout": timeout_seconds,
        }
        self.client = MultiServerMCPClient(
            {
                server_name: server_definition
            }
        )
        self._tool_cache: dict[str, Any] = {}

    def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return anyio.run(self._call_tool_async, tool_name, arguments)

        result: Any = None
        error: Exception | None = None

        def runner() -> None:
            nonlocal result, error
            try:
                result = anyio.run(self._call_tool_async, tool_name, arguments)
            except Exception as exc:  # pragma: no cover - passthrough branch
                error = exc

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        thread.join()
        if error is not None:
            raise error
        if result is None:
            raise RuntimeError("MCP tool call finished without a result.")
        return result

    async def _call_tool_async(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> Any:
        tool = await self._get_tool(tool_name)
        with anyio.fail_after(self.timeout_seconds):
            return await tool.ainvoke(arguments)

    async def _get_tool(self, tool_name: str) -> Any:
        cached = self._tool_cache.get(tool_name)
        if cached is not None:
            return cached
        tools = await self.client.get_tools(server_name=self.server_name)
        self._tool_cache = {tool.name: tool for tool in tools}
        if tool_name not in self._tool_cache:
            raise RuntimeError(f"MCP tool {tool_name} not found on server {self.server_name}.")
        return self._tool_cache[tool_name]


class LogMCPService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.server_config = (
            MCPServerConfig(url=settings.log_mcp_url)
            if settings.log_mcp_enabled and settings.log_mcp_url
            else None
        )
        self.client = (
            CodexMCPToolClient(
                settings.log_mcp_server_name,
                self.server_config,
                timeout_seconds=settings.log_mcp_request_timeout_seconds,
            )
            if self.server_config
            else None
        )

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def search_logs(
        self,
        *,
        region_id: str,
        project: str,
        logstores: list[str],
        query_plan_id: str,
        query_phrases: list[str],
        start: datetime,
        end: datetime,
        ticket_id: str | None,
        request_id: str | None,
        limit: int,
        required_level: str | None = None,
    ) -> LogSearchResult:
        if self.client is None:
            raise LogMCPDisabledError("Log MCP is disabled.")
        normalized_logstores = [logstore for logstore in logstores if logstore]
        if not normalized_logstores:
            normalized_logstores = [project]
        normalized_phrases = [phrase.strip() for phrase in query_phrases if phrase and phrase.strip()]
        if not normalized_phrases:
            normalized_phrases = ["*"]
        normalized_required_level = (required_level or "").strip().upper() or None
        query_limit = min(max(limit * 5, limit), 100) if normalized_required_level else limit
        windows = self._candidate_windows(start, end)
        attempts: list[LogSearchAttempt] = []
        collected_hits: list[LogSearchHit] = []
        for logstore in dict.fromkeys(normalized_logstores):
            for query_phrase in dict.fromkeys(normalized_phrases):
                query = self._build_query(query_phrase, ticket_id, request_id)
                for from_time, to_time in windows:
                    total = self._query_total(
                        region_id=region_id,
                        project=project,
                        logstore=logstore,
                        query=query,
                        from_time=from_time,
                        to_time=to_time,
                    )
                    attempts.append(
                        LogSearchAttempt(
                            logstore=logstore,
                            query_phrase=query_phrase,
                            query=query,
                            from_time=from_time,
                            to_time=to_time,
                            total=total,
                        )
                    )
                    if total <= 0:
                        continue
                    rows = self._query_logs(
                        region_id=region_id,
                        project=project,
                        logstore=logstore,
                        query=query,
                        from_time=from_time,
                        to_time=to_time,
                        limit=query_limit,
                    )
                    hits = self._to_hits(
                        rows,
                        project=project,
                        logstore=logstore,
                        query_template_id=query_plan_id,
                        ticket_id=ticket_id,
                        request_id=request_id,
                    )
                    if normalized_required_level:
                        hits = [
                            hit for hit in hits if hit.level == normalized_required_level
                        ]
                    if hits:
                        collected_hits.extend(hits)
                        break
        if collected_hits:
            ordered_hits = sorted(collected_hits, key=lambda item: item.created_at, reverse=True)[:limit]
            latest = ordered_hits[0]
            matching_attempt = next(
                (
                    attempt
                    for attempt in attempts
                    if attempt.logstore == latest.logstore and attempt.total > 0
                ),
                None,
            )
            return LogSearchResult(
                hits=ordered_hits,
                attempts=attempts,
                used_logstore=latest.logstore,
                used_query_phrase=matching_attempt.query_phrase if matching_attempt else None,
                used_query=matching_attempt.query if matching_attempt else None,
                used_window=(matching_attempt.from_time, matching_attempt.to_time)
                if matching_attempt
                else None,
            )
        return LogSearchResult(
            hits=[],
            attempts=attempts,
            used_logstore=None,
            used_query_phrase=None,
            used_query=None,
            used_window=None,
        )

    @staticmethod
    def _build_query(
        query_keyword: str,
        ticket_id: str | None,
        request_id: str | None,
    ) -> str:
        tokens = [
            token
            for token in (query_keyword, ticket_id, request_id)
            if token and str(token).strip() != "*"
        ]
        escaped_tokens = [
            str(token).replace('"', '\\"')
            for token in tokens
            if token
        ]
        normalized = [
            f'"{token}"'
            for token in escaped_tokens
        ]
        return " AND ".join(normalized) if normalized else "*"

    @staticmethod
    def _candidate_windows(start: datetime, end: datetime) -> list[tuple[str, str]]:
        anchor = end if end >= start else datetime.now(UTC)
        requested = (_format_time(start), _format_time(end))
        # The user-selected window is the primary evidence scope. Shorter and
        # longer fallbacks are only consulted when that scope has no results.
        windows = [requested]
        for delta in (timedelta(minutes=15), timedelta(hours=2), timedelta(hours=24)):
            candidate = (_format_time(anchor - delta), _format_time(anchor))
            if candidate not in windows:
                windows.append(candidate)
        return windows

    def _query_total(
        self,
        *,
        region_id: str,
        project: str,
        logstore: str,
        query: str,
        from_time: str,
        to_time: str,
    ) -> int:
        payload = self._invoke_sls_query(
            region_id=region_id,
            project=project,
            logstore=logstore,
            query=f"{query} | SELECT count(1) AS total",
            from_time=from_time,
            to_time=to_time,
            limit=1,
        )
        rows = payload.get("data") or []
        if not rows:
            return 0
        raw_total = rows[0].get("total") or rows[0].get("count") or 0
        return int(str(raw_total))

    def _query_logs(
        self,
        *,
        region_id: str,
        project: str,
        logstore: str,
        query: str,
        from_time: str,
        to_time: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        payload = self._invoke_sls_query(
            region_id=region_id,
            project=project,
            logstore=logstore,
            query=query,
            from_time=from_time,
            to_time=to_time,
            limit=min(max(limit, 1), 100),
        )
        rows = payload.get("data") or []
        return [row for row in rows if isinstance(row, dict)]

    def _invoke_sls_query(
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
        if self.client is None:  # Defensive guard for direct/private callers.
            raise LogMCPDisabledError("Log MCP is disabled.")
        result = self.client.call_tool(
            "search_logs",
            {
                "region_id": region_id,
                "project": project,
                "logstore": logstore,
                "query": query,
                "from_time": from_time,
                "to_time": to_time,
                "limit": limit,
            },
        )
        if isinstance(result, dict):
            structured_content = result.get("structuredContent") or result.get("structured_content")
            if isinstance(structured_content, dict):
                payload = structured_content
                if payload.get("error"):
                    raise RuntimeError(payload.get("message") or "SLS query failed.")
                return payload
            content = result.get("content") or []
        elif isinstance(result, list):
            content = result
        else:
            raise RuntimeError(f"Unexpected MCP tool result type: {type(result)!r}")
        text_items = [
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        raw_text = "\n".join(part for part in text_items if part).strip()
        if not raw_text:
            raise RuntimeError("MCP tool returned no text content.")
        payload = json.loads(raw_text)
        if payload.get("error"):
            raise RuntimeError(payload.get("message") or "SLS query failed.")
        return payload

    @staticmethod
    def _to_hits(
        rows: list[dict[str, Any]],
        *,
        project: str,
        logstore: str,
        query_template_id: str,
        ticket_id: str | None,
        request_id: str | None,
    ) -> list[LogSearchHit]:
        hits: list[LogSearchHit] = []
        for row in rows:
            message = (
                str(row.get("content") or row.get("message") or row.get("msg") or "")
                or json.dumps(row, ensure_ascii=False)
            )
            hits.append(
                LogSearchHit(
                    project=project,
                    logstore=logstore,
                    query_template_id=query_template_id,
                    ticket_id=ticket_id or _pick_first(row, "ticketId", "ticket_id"),
                    request_id=request_id or _pick_first(row, "requestId", "request_id"),
                    level=_infer_level(row, message),
                    message=message,
                    error_code=_pick_first(row, "errorCode", "error_code"),
                    payload=row,
                    created_at=_parse_timestamp(row.get("__time__")),
                )
            )
        hits.sort(key=lambda item: item.created_at, reverse=True)
        return hits


def _pick_first(row: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key)
        if value not in {None, ""}:
            return str(value)
    return None


def _infer_level(row: dict[str, Any], message: str) -> str:
    explicit = _pick_first(row, "level", "__level__")
    if explicit:
        return explicit.upper()
    prefix_match = re.search(
        r"\[\s*(TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\s*\]",
        message,
        flags=re.IGNORECASE,
    )
    if prefix_match:
        return prefix_match.group(1).upper()
    normalized = message.upper()
    if "ERROR" in normalized or "EXCEPTION" in normalized:
        return "ERROR"
    if "WARN" in normalized:
        return "WARN"
    return "INFO"


def _parse_timestamp(raw_value: Any) -> datetime:
    if raw_value is None:
        return datetime.now(UTC)
    text = str(raw_value).strip()
    if text.isdigit():
        value = int(text)
        if value > 10_000_000_000:
            value = value // 1000
        return datetime.fromtimestamp(value, tz=UTC)
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(UTC)


def _format_time(value: datetime) -> str:
    return str(int(value.timestamp()))
