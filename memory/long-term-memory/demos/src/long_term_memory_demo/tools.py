from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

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
    user_id: str
    product_name: str
    purchased_on: date
    status: str
    refund_status: str
    logistics_status: str


class TeachingOrderTool:
    """只返回教学构造数据，代表真实项目中的订单/售后 API。"""

    _ORDER_ID = re.compile(r"\bORD-[A-Z0-9-]+\b", re.IGNORECASE)

    def __init__(self, *, today: date | None = None) -> None:
        self._today = today or date.today()
        self._orders = {
            "ORD-2026-001": OrderRecord(
                order_id="ORD-2026-001",
                user_id="customer-1001",
                product_name="黑色运动鞋",
                purchased_on=date(2026, 9, 2),
                status="已发货",
                refund_status="未申请退款",
                logistics_status="运输中，预计明天送达",
            ),
            "ORD-2026-002": OrderRecord(
                order_id="ORD-2026-002",
                user_id="customer-1001",
                product_name="白色连衣裙",
                purchased_on=date(2026, 9, 1),
                status="售后处理中",
                refund_status="退款审核中",
                logistics_status="已退回商家",
            ),
            "ORD-2026-003": OrderRecord(
                order_id="ORD-2026-003",
                user_id="customer-1001",
                product_name="蓝色跑鞋",
                purchased_on=self._today - timedelta(days=1),
                status="待发货",
                refund_status="未申请退款",
                logistics_status="商家尚未发货",
            ),
        }

    def query(self, message: str, *, user_id: str) -> str | None:
        if not any(keyword in message for keyword in TRANSACTION_KEYWORDS):
            return None
        match = self._ORDER_ID.search(message)
        if not match and "昨天" in message and "鞋" in message:
            matches = [
                order
                for order in self._orders.values()
                if order.user_id == user_id
                and order.purchased_on == self._today - timedelta(days=1)
                and "鞋" in order.product_name
            ]
            if len(matches) == 1:
                return self._format_result(matches[0])
            if len(matches) > 1:
                products = "、".join(
                    f"{order.product_name}（{order.order_id}）" for order in matches
                )
                return f"找到多笔符合条件的订单：{products}。请确认具体商品。"
        if not match:
            return "业务系统需要订单号，请用户提供类似 ORD-2026-001 的订单号。"
        order_id = match.group(0).upper()
        order = self._orders.get(order_id)
        if order is None or order.user_id != user_id:
            return f"业务系统未找到订单 {order_id}。"
        return self._format_result(order)

    @staticmethod
    def _format_result(order: OrderRecord) -> str:
        return (
            f"业务系统实时结果：订单 {order.order_id}，订单状态={order.status}，"
            f"商品={order.product_name}，退款状态={order.refund_status}，"
            f"物流状态={order.logistics_status}。"
        )
