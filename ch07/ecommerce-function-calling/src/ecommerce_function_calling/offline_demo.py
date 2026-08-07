from __future__ import annotations

import json

from ecommerce_function_calling.tools import ToolContext, execute_tool


def render_reply(tool_output: str) -> str:
    payload = json.loads(tool_output)
    if not payload["ok"]:
        return "订单查询没有成功，请稍后再试或转人工客服。"

    orders = payload["data"]["orders"]
    if not orders:
        return "没有查到符合这些线索的订单，请再告诉我商品名称或订单号。"

    order = orders[0]
    reply = f"查到了，您昨天购买的{order['product_name']}当前是{order['status_text']}"
    if order["expected_ship_at"]:
        reply += f"，预计最晚在{order['expected_ship_at']}发出"
    return reply + "。"


def main() -> None:
    # 模拟模型根据“昨天”生成结构化参数，Host 再用可信会话身份执行。
    proposed_arguments = {"ordered_date": "2026-07-25"}
    print("1. 模型提出工具调用：query_order")
    print(json.dumps(proposed_arguments, ensure_ascii=False))

    tool_output = execute_tool(
        "query_order",
        proposed_arguments,
        ToolContext(customer_id="C001"),
    )
    print("\n2. Host 返回工具结果：")
    print(tool_output)

    print("\n3. 模型基于结果回复：")
    print(render_reply(tool_output))


if __name__ == "__main__":
    main()
