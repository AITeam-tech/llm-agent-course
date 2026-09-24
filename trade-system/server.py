"""交易状态模拟服务；仅用于课程演示与接口联调。"""

import random
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal

from fastapi import FastAPI, Query, Response
from pydantic import BaseModel, Field


class OrderStatus(str, Enum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PAID = "PAID"
    SHIPPED = "SHIPPED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REFUNDED = "REFUNDED"


STATUS_NAMES = {
    OrderStatus.PENDING_PAYMENT: "待支付",
    OrderStatus.PAID: "已支付",
    OrderStatus.SHIPPED: "已发货",
    OrderStatus.COMPLETED: "已完成",
    OrderStatus.CANCELLED: "已取消",
    OrderStatus.REFUNDED: "已退款",
}


class OrderStatusResponse(BaseModel):
    order_no: str = Field(description="请求中的交易单号")
    status: OrderStatus = Field(description="随机生成的订单状态码")
    status_name: str = Field(description="订单状态中文名称")
    queried_at: datetime = Field(description="本次查询时间，UTC")
    mock: Literal[True] = Field(default=True, description="模拟数据标记")


app = FastAPI(
    title="交易系统",
    description="输入交易单号，随机返回订单状态。仅用于演示，不查询真实订单。",
    version="1.0.0",
)


@app.get("/health", summary="健康检查")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "trade-system"}


@app.get(
    "/api/orders/status",
    response_model=OrderStatusResponse,
    summary="查询订单状态",
    description="每次请求独立随机抽取状态，可能连续相同，也可能不符合真实订单状态流转。",
)
def query_order_status(
    order_no: Annotated[
        str,
        Query(
            min_length=1,
            max_length=64,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$",
            description="交易单号：1～64 位，以英文字母或数字开头，可包含下划线和连字符",
            examples=["ORDER_DEMO_001"],
        ),
    ],
    response: Response,
) -> OrderStatusResponse:
    response.headers["Cache-Control"] = "no-store"
    status = random.choice(tuple(OrderStatus))
    return OrderStatusResponse(
        order_no=order_no,
        status=status,
        status_name=STATUS_NAMES[status],
        queried_at=datetime.now(timezone.utc),
    )
