from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ecommerce_function_calling.domain import BusinessError, query_orders


ORDER_TOOL_SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "query_order",
        "description": (
            "查询当前已核验客户的订单状态。用户询问订单是否发货、什么时候发货，"
            "或只提供商品、下单日期、订单号中的部分线索时调用。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "订单号；用户未提供时不要猜测。",
                },
                "product_keyword": {
                    "type": "string",
                    "description": "用户提到的商品关键词，例如“耳机”。",
                },
                "ordered_date": {
                    "type": "string",
                    "description": "下单日期，格式为 YYYY-MM-DD；需要结合当前日期换算“昨天”。",
                },
            },
            "additionalProperties": False,
        },
    },
}


class QueryOrderArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str | None = Field(default=None, min_length=6, max_length=32)
    product_keyword: str | None = Field(default=None, min_length=1, max_length=30)
    ordered_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )


@dataclass(frozen=True)
class ToolContext:
    """Trusted context supplied by the Host, never by the model."""

    customer_id: str


def execute_tool(
    tool_name: str,
    raw_arguments: str | dict[str, Any],
    context: ToolContext,
) -> str:
    """Validate and execute a model-proposed tool call."""
    if tool_name != "query_order":
        return _tool_error("UNKNOWN_TOOL", f"不支持的工具：{tool_name}")

    try:
        arguments = (
            json.loads(raw_arguments)
            if isinstance(raw_arguments, str)
            else raw_arguments
        )
        parsed = QueryOrderArguments.model_validate(arguments)
        result = query_orders(
            context.customer_id,
            order_id=parsed.order_id,
            product_keyword=parsed.product_keyword,
            ordered_date=parsed.ordered_date,
        )
    except json.JSONDecodeError:
        return _tool_error("INVALID_JSON", "工具参数不是合法 JSON")
    except ValidationError as exc:
        return _tool_error("INVALID_ARGUMENTS", exc.errors(include_url=False))
    except BusinessError as exc:
        return _tool_error("BUSINESS_ERROR", str(exc))

    return json.dumps(
        {"ok": True, "data": result.model_dump()},
        ensure_ascii=False,
    )


def _tool_error(code: str, message: object) -> str:
    return json.dumps(
        {"ok": False, "error": {"code": code, "message": message}},
        ensure_ascii=False,
    )
