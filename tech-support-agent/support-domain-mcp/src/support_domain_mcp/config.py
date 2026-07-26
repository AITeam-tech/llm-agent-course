from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Literal, Mapping

from dotenv import dotenv_values


class ServiceConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class LogTarget:
    region_id: str
    project: str
    logstores: frozenset[str]

    def matches(self, *, region_id: str, project: str, logstore: str) -> bool:
        return (
            self.region_id == region_id
            and self.project == project
            and logstore in self.logstores
        )


@dataclass(frozen=True)
class UpstreamMCPSettings:
    transport: Literal["stdio", "streamable_http"]
    url: str | None = None
    command: str | None = None
    args: tuple[str, ...] = ()
    environment: dict[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ServiceSettings:
    host: str
    port: int
    upstream: UpstreamMCPSettings | None
    request_timeout_seconds: float
    max_window_hours: int
    max_log_rows: int
    allowed_log_targets: tuple[LogTarget, ...]

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str | None] | None = None,
        *,
        project_root: Path | None = None,
    ) -> "ServiceSettings":
        root = project_root or Path(__file__).resolve().parents[3]
        environment_file = os.environ.get("SUPPORT_DOMAIN_MCP_ENV_FILE")
        values: dict[str, str | None] = {
            **dotenv_values(Path(environment_file) if environment_file else root / ".env"),
            **os.environ,
        }
        if environment is not None:
            values.update(environment)

        host = _text(values, "SUPPORT_DOMAIN_MCP_HOST", "127.0.0.1")
        port = _integer(values, "SUPPORT_DOMAIN_MCP_PORT", 8001, minimum=1, maximum=65535)
        timeout = _float(
            values,
            "SUPPORT_DOMAIN_MCP_REQUEST_TIMEOUT_SECONDS",
            20.0,
            minimum=0.1,
        )
        max_window_hours = _integer(
            values,
            "SUPPORT_DOMAIN_MCP_MAX_WINDOW_HOURS",
            24,
            minimum=1,
            maximum=168,
        )
        max_log_rows = _integer(
            values,
            "SUPPORT_DOMAIN_MCP_MAX_LOG_ROWS",
            100,
            minimum=1,
            maximum=1000,
        )
        raw_targets = _text(values, "SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS", "[]")
        return cls(
            host=host,
            port=port,
            upstream=_parse_upstream(values),
            request_timeout_seconds=timeout,
            max_window_hours=max_window_hours,
            max_log_rows=max_log_rows,
            allowed_log_targets=_parse_targets(raw_targets),
        )


def _parse_upstream(values: Mapping[str, str | None]) -> UpstreamMCPSettings | None:
    url = _optional_text(values.get("UPSTREAM_OBSERVABILITY_MCP_URL"))
    command = _optional_text(values.get("UPSTREAM_OBSERVABILITY_MCP_COMMAND"))
    if not url and not command:
        return None

    configured_transport = _optional_text(values.get("UPSTREAM_OBSERVABILITY_MCP_TRANSPORT"))
    if configured_transport is None:
        if url and command:
            raise ServiceConfigError(
                "Set UPSTREAM_OBSERVABILITY_MCP_TRANSPORT when both URL and command are configured."
            )
        transport = "streamable_http" if url else "stdio"
    else:
        transport = configured_transport
    if transport not in {"stdio", "streamable_http"}:
        raise ServiceConfigError(
            "UPSTREAM_OBSERVABILITY_MCP_TRANSPORT must be stdio or streamable_http."
        )
    if transport == "streamable_http":
        if not url:
            raise ServiceConfigError(
                "UPSTREAM_OBSERVABILITY_MCP_URL is required for streamable_http."
            )
        return UpstreamMCPSettings(transport="streamable_http", url=url)
    if not command:
        raise ServiceConfigError("UPSTREAM_OBSERVABILITY_MCP_COMMAND is required for stdio.")

    access_key_id = _optional_text(values.get("ALIBABA_CLOUD_ACCESS_KEY_ID"))
    access_key_secret = _optional_text(values.get("ALIBABA_CLOUD_ACCESS_KEY_SECRET"))
    if bool(access_key_id) != bool(access_key_secret):
        raise ServiceConfigError(
            "ALIBABA_CLOUD_ACCESS_KEY_ID and ALIBABA_CLOUD_ACCESS_KEY_SECRET must be configured together."
        )
    environment = (
        {
            "ALIBABA_CLOUD_ACCESS_KEY_ID": access_key_id,
            "ALIBABA_CLOUD_ACCESS_KEY_SECRET": access_key_secret,
        }
        if access_key_id and access_key_secret
        else {}
    )
    return UpstreamMCPSettings(
        transport="stdio",
        command=command,
        args=_parse_string_array(values, "UPSTREAM_OBSERVABILITY_MCP_ARGS"),
        environment=environment,
    )


def _parse_string_array(values: Mapping[str, str | None], name: str) -> tuple[str, ...]:
    raw_value = _text(values, name, "[]")
    try:
        parsed = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise ServiceConfigError(f"{name} must be a JSON array.") from exc
    if not isinstance(parsed, list) or not all(
        isinstance(item, str) and item.strip() for item in parsed
    ):
        raise ServiceConfigError(f"{name} must be a JSON array of non-empty strings.")
    return tuple(item.strip() for item in parsed)


def _parse_targets(raw_targets: str) -> tuple[LogTarget, ...]:
    try:
        values = json.loads(raw_targets)
    except json.JSONDecodeError as exc:
        raise ServiceConfigError("SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS must be valid JSON.") from exc
    if not isinstance(values, list):
        raise ServiceConfigError("SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS must be a JSON array.")

    targets: list[LogTarget] = []
    for item in values:
        if not isinstance(item, dict):
            raise ServiceConfigError("Each allowed log target must be an object.")
        region_id = _required_item_text(item, "region_id")
        project = _required_item_text(item, "project")
        logstores = item.get("logstores")
        if not isinstance(logstores, list) or not logstores or not all(
            isinstance(logstore, str) and logstore.strip() for logstore in logstores
        ):
            raise ServiceConfigError("Each allowed log target requires non-empty logstores.")
        targets.append(
            LogTarget(
                region_id=region_id,
                project=project,
                logstores=frozenset(logstore.strip() for logstore in logstores),
            )
        )
    return tuple(targets)


def _required_item_text(item: dict[object, object], name: str) -> str:
    value = item.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ServiceConfigError(f"Each allowed log target requires {name}.")
    return value.strip()


def _text(values: Mapping[str, str | None], name: str, default: str) -> str:
    return _optional_text(values.get(name)) or default


def _optional_text(value: str | None) -> str | None:
    normalized = (value or "").strip()
    return normalized or None


def _integer(
    values: Mapping[str, str | None],
    name: str,
    default: int,
    *,
    minimum: int,
    maximum: int,
) -> int:
    raw_value = _optional_text(values.get(name))
    try:
        value = default if raw_value is None else int(raw_value)
    except ValueError as exc:
        raise ServiceConfigError(f"{name} must be an integer.") from exc
    if not minimum <= value <= maximum:
        raise ServiceConfigError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _float(
    values: Mapping[str, str | None],
    name: str,
    default: float,
    *,
    minimum: float,
) -> float:
    raw_value = _optional_text(values.get(name))
    try:
        value = default if raw_value is None else float(raw_value)
    except ValueError as exc:
        raise ServiceConfigError(f"{name} must be numeric.") from exc
    if value < minimum:
        raise ServiceConfigError(f"{name} must be at least {minimum}.")
    return value
