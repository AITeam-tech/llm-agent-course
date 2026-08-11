from __future__ import annotations

from pydantic import BaseModel


class BusinessError(Exception):
    """Expected business error that is safe to return to the Agent."""


class OrderSummary(BaseModel):
    order_id: str
    product_name: str
    status: str
    status_text: str
    ordered_at: str
    expected_ship_at: str | None = None


class OrderQueryResult(BaseModel):
    orders: list[OrderSummary]
    total: int


ORDERS: tuple[dict[str, object], ...] = (
    {
        "order_id": "O20260725001",
        "customer_id": "C001",
        "product_name": "降噪蓝牙耳机",
        "status": "PAID_UNSHIPPED",
        "status_text": "已付款，待发货",
        "ordered_at": "2026-07-25 21:18:00",
        "expected_ship_at": "2026-07-27 18:00:00",
        "settlement_price": 169.0,
        "risk_tag": "LOW",
    },
    {
        "order_id": "O20260724002",
        "customer_id": "C001",
        "product_name": "透明防摔手机壳",
        "status": "SHIPPED",
        "status_text": "已发货",
        "ordered_at": "2026-07-24 10:05:00",
        "expected_ship_at": None,
        "settlement_price": 18.0,
        "risk_tag": "LOW",
    },
    {
        "order_id": "O20260725003",
        "customer_id": "C002",
        "product_name": "便携充电宝",
        "status": "PAID_UNSHIPPED",
        "status_text": "已付款，待发货",
        "ordered_at": "2026-07-25 09:00:00",
        "expected_ship_at": "2026-07-28 20:00:00",
        "settlement_price": 88.0,
        "risk_tag": "REVIEW",
    },
)


def query_orders(
    customer_id: str,
    *,
    order_id: str | None = None,
    product_keyword: str | None = None,
    ordered_date: str | None = None,
) -> OrderQueryResult:
    """Query orders owned by a verified customer and return minimal fields."""
    matches: list[OrderSummary] = []

    for order in ORDERS:
        if order["customer_id"] != customer_id:
            continue
        if order_id and order["order_id"] != order_id:
            continue
        if product_keyword and product_keyword not in str(order["product_name"]):
            continue
        if ordered_date and not str(order["ordered_at"]).startswith(ordered_date):
            continue

        matches.append(
            OrderSummary(
                order_id=str(order["order_id"]),
                product_name=str(order["product_name"]),
                status=str(order["status"]),
                status_text=str(order["status_text"]),
                ordered_at=str(order["ordered_at"]),
                expected_ship_at=(
                    str(order["expected_ship_at"])
                    if order["expected_ship_at"] is not None
                    else None
                ),
            )
        )

    matches.sort(key=lambda item: item.ordered_at, reverse=True)
    if order_id and not matches:
        raise BusinessError("未找到该订单，或当前客户无权访问")

    return OrderQueryResult(orders=matches[:5], total=len(matches))
