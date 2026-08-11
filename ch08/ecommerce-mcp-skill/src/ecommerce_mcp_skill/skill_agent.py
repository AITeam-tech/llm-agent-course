from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SKILL_DIR = PROJECT_DIR / "skills" / "unshipped-order-sop"


def load_skill_text(skill_dir: Path = DEFAULT_SKILL_DIR) -> str:
    parts = [(skill_dir / "SKILL.md").read_text(encoding="utf-8")]
    for ref in sorted((skill_dir / "references").glob("*.md")):
        parts.append(ref.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


def skill_description(skill_text: str) -> str:
    for line in skill_text.splitlines():
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip()
    return "未发货处理 SOP"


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


def choose_order(orders: list[dict], user_message: str) -> dict:
    for order in orders:
        if order["product_name"] in user_message:
            return order
    for order in orders:
        if order["status"] == "PAID_UNSHIPPED":
            return order
    return orders[0]


def render_voice_reply(evaluation: dict) -> str:
    if evaluation["suggested_action"] == "explain_and_wait":
        return (
            f"查到了，您的{evaluation['product_name']}还没有发货，原因是{evaluation['reason']}。"
            f"预计最晚 {evaluation['expected_ship_at']} 发出。"
            "如果您不想继续等待，发货前也可以申请退款。"
        )
    return (
        f"查到了，您的{evaluation['product_name']}仍未发货，{evaluation['reason']}。"
        "这单建议我先帮您创建催发货工单；如果您确认，我再提交。"
    )


async def run_agent(
    user_message: str,
    customer_id: str,
    url: str = "http://127.0.0.1:8000/mcp",
) -> None:
    skill_text = load_skill_text()
    print("已加载 Skill：unshipped-order-sop")
    print("Skill 摘要：", skill_description(skill_text))

    async with streamable_http_client(url) as (
        read_stream,
        write_stream,
        _,
    ):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            orders_result = await session.call_tool(
                "get_customer_orders",
                arguments={"customer_id": customer_id, "limit": 5},
            )
            orders = as_jsonable(orders_result)["orders"]
            target = choose_order(orders, user_message)

            evaluation_result = await session.call_tool(
                "evaluate_unshipped_order",
                arguments={"customer_id": customer_id, "order_id": target["order_id"]},
            )
            evaluation = as_jsonable(evaluation_result)

            print("目标订单：", target["order_id"], target["product_name"])
            print("SOP 判断：", evaluation["suggested_action"])
            print("客服回复：", render_voice_reply(evaluation))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("message", nargs="?", default="为什么我昨天买的东西还没发货？")
    parser.add_argument("--customer-id", default="C001")
    parser.add_argument("--url", default="http://127.0.0.1:8000/mcp")
    args = parser.parse_args()
    asyncio.run(run_agent(args.message, args.customer_id, args.url))


if __name__ == "__main__":
    main()
