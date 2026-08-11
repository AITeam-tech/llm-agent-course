from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class BusinessError(Exception):
    """Expected business error that can be safely shown to the agent."""


class OrderSummary(BaseModel):
    order_id: str
    product_name: str
    status: str
    status_text: str
    ordered_at: str


class OrderDetail(OrderSummary):
    customer_id: str
    tracking_no: str | None = None
    expected_ship_at: str | None = None
    unshipped_reason: str | None = None
    can_refund_before_ship: bool = False


class OrderListResult(BaseModel):
    orders: list[OrderSummary]


class LogisticsResult(BaseModel):
    order_id: str
    status: str
    latest_event: str
    updated_at: str
    estimated_delivery: str | None = None


class UnshippedEvaluation(BaseModel):
    order_id: str
    product_name: str
    status_text: str
    reason: str
    expected_ship_at: str | None
    can_refund_before_ship: bool
    suggested_action: Literal["explain_and_wait", "create_urge_ticket", "offer_refund"]
    reply_points: list[str] = Field(min_length=1)


class TicketResult(BaseModel):
    ticket_id: str
    order_id: str
    status: str
    message: str


ORDERS: dict[str, dict] = {
    "O20260725001": {
        "order_id": "O20260725001",
        "customer_id": "C001",
        "product_name": "降噪蓝牙耳机",
        "status": "PAID_UNSHIPPED",
        "status_text": "已付款，待发货",
        "ordered_at": "2026-07-25 21:18:00",
        "expected_ship_at": "2026-07-27 18:00:00",
        "unshipped_reason": "商品正在从华东仓调拨，仍在承诺发货时效内",
        "can_refund_before_ship": True,
    },
    "O20260724002": {
        "order_id": "O20260724002",
        "customer_id": "C001",
        "product_name": "透明防摔手机壳",
        "status": "SHIPPED",
        "status_text": "已发货",
        "ordered_at": "2026-07-24 10:05:00",
        "tracking_no": "SF202607240088",
    },
    "O20260723003": {
        "order_id": "O20260723003",
        "customer_id": "C002",
        "product_name": "便携充电宝",
        "status": "PAID_UNSHIPPED",
        "status_text": "已付款，待发货",
        "ordered_at": "2026-07-23 09:00:00",
        "expected_ship_at": "2026-07-26 20:00:00",
        "unshipped_reason": "仓库库存复核中，已超过常规发货时效",
        "can_refund_before_ship": True,
    },
}


LOGISTICS: dict[str, dict] = {
    "SF202607240088": {
        "status": "IN_TRANSIT",
        "latest_event": "包裹已到达上海虹桥分拨中心",
        "updated_at": "2026-07-26 09:20:00",
        "estimated_delivery": "2026-07-27",
    }
}


TICKETS: dict[str, TicketResult] = {}


def list_customer_orders(customer_id: str, limit: int = 5) -> OrderListResult:
    orders = [
        OrderSummary(
            order_id=order["order_id"],
            product_name=order["product_name"],
            status=order["status"],
            status_text=order["status_text"],
            ordered_at=order["ordered_at"],
        )
        for order in ORDERS.values()
        if order["customer_id"] == customer_id
    ]
    orders.sort(key=lambda item: item.ordered_at, reverse=True)
    return OrderListResult(orders=orders[:limit])


def get_owned_order(customer_id: str, order_id: str) -> OrderDetail:
    order = ORDERS.get(order_id)
    if order is None:
        raise BusinessError("未找到该订单")
    if order["customer_id"] != customer_id:
        raise BusinessError("无权访问该订单")
    return OrderDetail(**order)


def query_order_logistics(customer_id: str, order_id: str) -> LogisticsResult:
    order = get_owned_order(customer_id, order_id)
    if not order.tracking_no:
        raise BusinessError("该订单尚未发货，暂无物流信息")
    event = LOGISTICS.get(order.tracking_no)
    if event is None:
        raise BusinessError("暂未查到物流轨迹")
    return LogisticsResult(order_id=order_id, **event)


def evaluate_unshipped_order(customer_id: str, order_id: str) -> UnshippedEvaluation:
    order = get_owned_order(customer_id, order_id)
    if order.status != "PAID_UNSHIPPED":
        raise BusinessError(f"该订单当前状态为{order.status_text}，不属于未发货处理场景")

    overdue = order.order_id == "O20260723003"
    if overdue:
        action: Literal["explain_and_wait", "create_urge_ticket", "offer_refund"] = "create_urge_ticket"
        reply_points = [
            "先说明已经查到订单仍未发货",
            "解释当前原因，并承认已超过常规时效",
            "询问用户是否需要创建催发货工单或改为退款",
        ]
    else:
        action = "explain_and_wait"
        reply_points = [
            "先说明订单仍在承诺发货时效内",
            "给出预计最晚发货时间",
            "如果用户不想等待，再说明发货前可申请退款",
        ]

    return UnshippedEvaluation(
        order_id=order.order_id,
        product_name=order.product_name,
        status_text=order.status_text,
        reason=order.unshipped_reason or "暂无更多异常原因",
        expected_ship_at=order.expected_ship_at,
        can_refund_before_ship=order.can_refund_before_ship,
        suggested_action=action,
        reply_points=reply_points,
    )


def create_ticket(
    customer_id: str,
    order_id: str,
    issue_type: Literal["催发货", "物流停滞", "退款咨询", "其他"],
    description: str,
    idempotency_key: str | None = None,
) -> TicketResult:
    get_owned_order(customer_id, order_id)
    key = idempotency_key or str(uuid4())
    if key in TICKETS:
        return TICKETS[key]

    result = TicketResult(
        ticket_id=f"T{len(TICKETS) + 1:06d}",
        order_id=order_id,
        status="CREATED",
        message=f"已创建{issue_type}工单：{description}",
    )
    TICKETS[key] = result
    return result
