from __future__ import annotations

import re
from dataclasses import dataclass

TRANSACTION_KEYWORDS = (
    "订单",
    "退款",
    "支付",
    "物流",
    "快递",
    "库存",
    "发货",
)


@dataclass(frozen=True)
class OrderRecord:
    order_id: str
    status: str
    refund_status: str
    logistics_status: str


class TeachingOrderTool:
    """只返回教学构造数据，代表真实项目中的订单/售后 API。"""

    _ORDER_ID = re.compile(r"\bORD-[A-Z0-9-]+\b", re.IGNORECASE)

    def __init__(self) -> None:
        self._orders = {
            "ORD-2026-001": OrderRecord(
                order_id="ORD-2026-001",
                status="已发货",
                refund_status="未申请退款",
                logistics_status="运输中，预计明天送达",
            ),
            "ORD-2026-002": OrderRecord(
                order_id="ORD-2026-002",
                status="售后处理中",
                refund_status="退款审核中",
                logistics_status="已退回商家",
            ),
        }

    def query(self, message: str) -> str | None:
        if not any(keyword in message for keyword in TRANSACTION_KEYWORDS):
            return None
        match = self._ORDER_ID.search(message)
        if not match:
            return "业务系统需要订单号，请用户提供类似 ORD-2026-001 的订单号。"
        order_id = match.group(0).upper()
        order = self._orders.get(order_id)
        if order is None:
            return f"业务系统未找到订单 {order_id}。"
        return (
            f"业务系统实时结果：订单 {order.order_id}，订单状态={order.status}，"
            f"退款状态={order.refund_status}，物流状态={order.logistics_status}。"
        )
