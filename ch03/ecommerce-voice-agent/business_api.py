"""仅调用固定只读接口，并把经过校验的查询事实返回给模型。"""
from __future__ import annotations

from datetime import datetime, timedelta
import math
import os
import re
from typing import Any, Optional

import httpx


IDENTIFIER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
ORDER_STATUS_NAMES = {
    "PENDING_PAYMENT": "待支付",
    "PAID": "已支付",
    "SHIPPED": "已发货",
    "COMPLETED": "已完成",
    "CANCELLED": "已取消",
    "REFUNDED": "已退款",
}
LOGISTICS_STATUS_NAMES = {
    "PENDING_PICKUP": "待揽收",
    "PICKED_UP": "已揽收",
    "IN_TRANSIT": "运输中",
    "OUT_FOR_DELIVERY": "派送中",
    "DELIVERED": "已签收",
    "EXCEPTION": "物流异常",
}


def _identifier_schema(description: str) -> dict[str, Any]:
    return {
        "type": "string", "minLength": 1, "maxLength": 64,
        "pattern": IDENTIFIER_PATTERN, "description": description,
    }


TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "query_order_status",
            "description": (
                "根据用户明确提供的交易单号查询当前订单状态。"
                "缺少单号时先追问；不能修改订单、催单或退款。返回值包含模拟数据标记。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"order_no": _identifier_schema("用户提供的交易单号，不得编造或改写")},
                "required": ["order_no"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_logistics_status",
            "description": (
                "根据用户明确提供的物流单号查询当前物流状态。仅有交易单号无法查询物流，"
                "必须先追问物流单号；可一并传入用户提供的交易单号，但接口不验证两单关联。"
                "返回值不包含预计送达时间、轨迹或异常原因。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "logistics_no": _identifier_schema("用户提供的物流单号，不得用交易单号替代或自行推断"),
                    "order_no": _identifier_schema("可选的用户提供的交易单号，仅回显，不验证与物流单号的关联"),
                },
                "required": ["logistics_no"],
                "additionalProperties": False,
            },
        },
    },
]


_TOOLS = {
    "query_order_status": {
        "source": "trade-system", "path": "/api/orders/status",
        "required": {"order_no"}, "allowed": {"order_no"},
        "status_names": ORDER_STATUS_NAMES,
    },
    "query_logistics_status": {
        "source": "logistics-system", "path": "/api/logistics/status",
        "required": {"logistics_no"}, "allowed": {"logistics_no", "order_no"},
        "status_names": LOGISTICS_STATUS_NAMES,
    },
}


def _failure(source: str, code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "source": source, "error": {"code": code, "message": message}}


def _valid_identifier(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(IDENTIFIER_PATTERN, value) is not None


def _valid_base_url(value: Any) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    try:
        url = httpx.URL(value)
        return (
            url.scheme in {"http", "https"} and bool(url.host)
            and not url.userinfo and not url.query and not url.fragment
        )
    except (TypeError, ValueError, httpx.InvalidURL):
        return False


def _response_data(payload: Any, arguments: dict, tool: dict) -> Optional[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("mock") is not True:
        return None
    status = payload.get("status")
    if not isinstance(status, str) or status not in tool["status_names"]:
        return None
    if payload.get("status_name") != tool["status_names"][status]:
        return None
    identifiers = tool["allowed"]
    if any(key not in payload or payload[key] != arguments.get(key) for key in identifiers):
        return None
    queried_at = payload.get("queried_at")
    if not isinstance(queried_at, str):
        return None
    try:
        timestamp = datetime.fromisoformat(queried_at.replace("Z", "+00:00"))
        if timestamp.utcoffset() != timedelta(0):
            return None
    except (ValueError, OverflowError):
        return None
    # 上游未知字段可能包含自由文本或内部错误，不进入模型上下文。
    return {
        **{key: payload[key] for key in sorted(identifiers)},
        "status": status, "status_name": payload["status_name"],
        "queried_at": queried_at, "mock": True,
    }


class BusinessAPIClient:
    """每次调用创建独立 HTTP 请求；无缓存、重试、重定向或模型认证头。"""

    def __init__(
        self,
        *,
        trade_base_url: Optional[str] = None,
        logistics_base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.base_urls = {
            "trade-system": (
                trade_base_url if trade_base_url is not None
                else os.environ.get("TRADE_API_BASE_URL", "http://127.0.0.1:8101")
            ),
            "logistics-system": (
                logistics_base_url if logistics_base_url is not None
                else os.environ.get("LOGISTICS_API_BASE_URL", "http://127.0.0.1:8102")
            ),
        }
        raw_timeout = timeout if timeout is not None else os.environ.get("BUSINESS_API_TIMEOUT", "5")
        try:
            self.timeout = float(raw_timeout)
            self.valid_timeout = (
                not isinstance(raw_timeout, bool) and math.isfinite(self.timeout) and self.timeout > 0
            )
        except (ValueError, TypeError, OverflowError):
            self.timeout = 5.0
            self.valid_timeout = False
        self.transport = transport

    async def execute(self, name: str, arguments: dict) -> dict[str, Any]:
        tool = _TOOLS.get(name) if isinstance(name, str) else None
        if tool is None:
            return _failure("unknown", "unknown_tool", "不支持此查询操作，请使用已提供的查询工具。")
        source = tool["source"]
        if (
            not isinstance(arguments, dict)
            or not tool["required"].issubset(arguments)
            or not set(arguments).issubset(tool["allowed"])
            or not all(_valid_identifier(value) for value in arguments.values())
        ):
            return _failure(
                source, "invalid_arguments",
                "查询单号或参数不完整、格式不正确。请向用户核对所需单号，不要自行改写或补造。",
            )
        base_url = self.base_urls[source]
        if not _valid_base_url(base_url) or not self.valid_timeout:
            return _failure(source, "invalid_configuration", "查询服务配置无效，暂时无法查询，请联系维护人员。")
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport,
                follow_redirects=False, trust_env=False,
            ) as client:
                response = await client.get(base_url.rstrip("/") + tool["path"], params=arguments)
        except httpx.TimeoutException:
            return _failure(source, "timeout", "查询服务响应超时，本次未能确认状态，请稍后重试。")
        except (httpx.RequestError, httpx.InvalidURL):
            return _failure(source, "upstream_unavailable", "暂时无法连接查询服务，本次未能确认状态，请稍后重试。")
        if not 200 <= response.status_code < 300:
            return _failure(source, "upstream_http_error", "查询服务返回错误，本次未能确认状态，请稍后重试。")
        try:
            payload = response.json()
        except (ValueError, UnicodeError):
            payload = None
        data = _response_data(payload, arguments, tool)
        if data is None:
            return _failure(source, "invalid_response", "查询服务返回的数据不完整或格式异常，本次未能确认状态。")
        return {"ok": True, "source": source, "data": data}
