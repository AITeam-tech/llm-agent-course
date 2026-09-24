"""独立运行的物流状态模拟服务。"""

from datetime import datetime, timezone
from enum import StrEnum
import random
from typing import Annotated, Literal

from fastapi import FastAPI, Query, Response
from pydantic import BaseModel, Field


IDENTIFIER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class LogisticsStatus(StrEnum):
    PENDING_PICKUP = "PENDING_PICKUP"
    PICKED_UP = "PICKED_UP"
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    EXCEPTION = "EXCEPTION"


STATUS_NAMES = {
    LogisticsStatus.PENDING_PICKUP: "待揽收",
    LogisticsStatus.PICKED_UP: "已揽收",
    LogisticsStatus.IN_TRANSIT: "运输中",
    LogisticsStatus.OUT_FOR_DELIVERY: "派送中",
    LogisticsStatus.DELIVERED: "已签收",
    LogisticsStatus.EXCEPTION: "物流异常",
}


class LogisticsStatusResponse(BaseModel):
    logistics_no: str = Field(description="请求中的物流单号")
    order_no: str | None = Field(description="请求中的交易单号；未提供时为 null")
    status: LogisticsStatus = Field(description="本次随机生成的物流状态")
    status_name: str = Field(description="状态的中文名称")
    queried_at: datetime = Field(description="本次查询时间，采用 UTC 时区")
    mock: Literal[True] = Field(default=True, description="标识当前返回数据为模拟数据")


app = FastAPI(
    title="物流系统模拟接口",
    description="输入物流单号和可选交易单号，随机返回物流状态。仅用于本地开发与课程演示。",
    version="1.0.0",
)


@app.get("/health", summary="服务健康检查")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "logistics-system"}


@app.get(
    "/api/logistics/status",
    response_model=LogisticsStatusResponse,
    summary="查询物流状态",
)
def get_logistics_status(
    response: Response,
    logistics_no: Annotated[
        str,
        Query(
            min_length=1,
            max_length=64,
            pattern=IDENTIFIER_PATTERN,
            description="物流单号：1–64 位，以字母或数字开头，只允许字母、数字、下划线和连字符",
            examples=["SF_DEMO_001"],
        ),
    ],
    order_no: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=64,
            pattern=IDENTIFIER_PATTERN,
            description="可选交易单号，格式要求与物流单号相同；仅原样回传，不校验关联关系",
            examples=["ORDER_DEMO_001"],
        ),
    ] = None,
) -> LogisticsStatusResponse:
    status = random.choice(tuple(LogisticsStatus))
    response.headers["Cache-Control"] = "no-store"
    return LogisticsStatusResponse(
        logistics_no=logistics_no,
        order_no=order_no,
        status=status,
        status_name=STATUS_NAMES[status],
        queried_at=datetime.now(timezone.utc),
    )
