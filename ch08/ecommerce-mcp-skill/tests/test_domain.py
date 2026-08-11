import pytest

from ecommerce_mcp_skill.domain import (
    BusinessError,
    TICKETS,
    create_ticket,
    evaluate_unshipped_order,
    get_owned_order,
    list_customer_orders,
    query_order_logistics,
)


def test_list_customer_orders_returns_recent_customer_orders() -> None:
    result = list_customer_orders("C001")

    assert [order.order_id for order in result.orders] == [
        "O20260725001",
        "O20260724002",
    ]


def test_get_owned_order_rejects_cross_customer_access() -> None:
    with pytest.raises(BusinessError, match="无权访问该订单"):
        get_owned_order("C002", "O20260725001")


def test_query_logistics_requires_shipped_order() -> None:
    with pytest.raises(BusinessError, match="暂无物流信息"):
        query_order_logistics("C001", "O20260725001")


def test_evaluate_unshipped_order_returns_sop_decision() -> None:
    result = evaluate_unshipped_order("C001", "O20260725001")

    assert result.suggested_action == "explain_and_wait"
    assert result.can_refund_before_ship is True
    assert "预计最晚发货时间" in "".join(result.reply_points)


def test_create_ticket_is_idempotent() -> None:
    TICKETS.clear()

    first = create_ticket(
        "C001",
        "O20260725001",
        "催发货",
        "用户希望确认发货进度",
        "same-request-001",
    )
    second = create_ticket(
        "C001",
        "O20260725001",
        "催发货",
        "用户重复点击提交",
        "same-request-001",
    )

    assert first == second
    assert len(TICKETS) == 1
