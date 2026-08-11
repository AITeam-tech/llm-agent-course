from __future__ import annotations

import asyncio
import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def as_jsonable(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is None:
        structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    if getattr(result, "content", None):
        text = result.content[0].text
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return None


async def run_client(url: str = "http://127.0.0.1:8000/mcp") -> None:
    async with streamable_http_client(url) as (
        read_stream,
        write_stream,
        _,
    ):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("工具列表：", [tool.name for tool in tools.tools])

            orders = await session.call_tool(
                "get_customer_orders",
                arguments={"customer_id": "C001", "limit": 5},
            )
            print("订单结果：", json.dumps(as_jsonable(orders), ensure_ascii=False, indent=2))

            detail = await session.call_tool(
                "evaluate_unshipped_order",
                arguments={"customer_id": "C001", "order_id": "O20260725001"},
            )
            print("未发货判断：", json.dumps(as_jsonable(detail), ensure_ascii=False, indent=2))

            ticket = await session.call_tool(
                "create_service_ticket",
                arguments={
                    "customer_id": "C001",
                    "order_id": "O20260725001",
                    "issue_type": "催发货",
                    "description": "用户希望确认发货进度，请仓库协助跟进",
                    "idempotency_key": "voice-session-001",
                },
            )
            print("工单结果：", json.dumps(as_jsonable(ticket), ensure_ascii=False, indent=2))


def main() -> None:
    asyncio.run(run_client())


if __name__ == "__main__":
    main()
