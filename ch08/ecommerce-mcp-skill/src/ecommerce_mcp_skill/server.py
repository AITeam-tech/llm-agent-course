from __future__ import annotations

from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from ecommerce_mcp_skill.domain import (
    BusinessError,
    LogisticsResult,
    OrderDetail,
    OrderListResult,
    TicketResult,
    UnshippedEvaluation,
    create_ticket,
    evaluate_unshipped_order as evaluate_unshipped_order_impl,
    get_owned_order,
    list_customer_orders,
    query_order_logistics,
)


mcp = FastMCP("E-commerce Voice Service", json_response=True)


@mcp.tool()
def get_customer_orders(
    customer_id: str,
    limit: Annotated[int, Field(ge=1, le=10)] = 5,
) -> OrderListResult:
    """查询已核验客户的最近订单。

    当用户没有提供订单号，只描述了商品、下单时间或“昨天买的东西”时调用。
    """
    return list_customer_orders(customer_id, limit)


@mcp.tool()
def get_order_detail(customer_id: str, order_id: str) -> OrderDetail:
    """查询订单商品、状态、预计发货时间和物流单号等客服必要字段。"""
    return get_owned_order(customer_id, order_id)


@mcp.tool()
def query_logistics(customer_id: str, order_id: str) -> LogisticsResult:
    """查询已发货订单的最新物流节点和预计送达时间。"""
    return query_order_logistics(customer_id, order_id)


@mcp.tool()
def evaluate_unshipped_order(customer_id: str, order_id: str) -> UnshippedEvaluation:
    """判断未发货订单的原因、预计发货时间、退款可能性和建议处理动作。"""
    return evaluate_unshipped_order_impl(customer_id, order_id)


@mcp.tool()
def create_service_ticket(
    customer_id: str,
    order_id: str,
    issue_type: Literal["催发货", "物流停滞", "退款咨询", "其他"],
    description: Annotated[str, Field(min_length=5, max_length=200)],
    idempotency_key: Annotated[str, Field(min_length=8, max_length=64)],
) -> TicketResult:
    """创建售后工单。这是写操作，Host 必须先获得用户明确确认。"""
    return create_ticket(customer_id, order_id, issue_type, description, idempotency_key)


@mcp.resource("policy://shipping/unshipped-order-sop")
def unshipped_order_sop() -> str:
    """未发货咨询处理 SOP。"""
    return (
        "1. 先核验用户身份，并查询最近订单。\n"
        "2. 如果用户没有给订单号，根据商品名、下单时间和状态定位目标订单。\n"
        "3. 对待发货订单调用 evaluate_unshipped_order，不得凭经验猜测原因。\n"
        "4. 如果仍在承诺时效内，说明原因和预计最晚发货时间。\n"
        "5. 如果超过时效，先表达歉意，再询问是否创建催发货工单。\n"
        "6. 取消订单、退款、创建工单等写操作必须经过用户确认。"
    )


@mcp.prompt()
def unshipped_order_reply(
    product_name: str,
    reason: str,
    expected_ship_at: str | None,
    can_refund_before_ship: bool,
) -> str:
    """生成未发货咨询的语音客服回复模板。"""
    refund_text = "如您不想继续等待，发货前可以申请退款。" if can_refund_before_ship else "当前订单暂不支持自助退款。"
    return (
        "请生成一段 80 字以内、适合语音播报的客服回复。"
        f"商品：{product_name}；未发货原因：{reason}；"
        f"预计最晚发货时间：{expected_ship_at or '暂无明确时间'}；"
        f"退款说明：{refund_text}"
        "要求：先给事实，再给选择，不得承诺未查询到的信息。"
    )


def main() -> None:
    try:
        mcp.run(transport="streamable-http")
    except BusinessError as exc:
        raise RuntimeError(str(exc)) from exc
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
