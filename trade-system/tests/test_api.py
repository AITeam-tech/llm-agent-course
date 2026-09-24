from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from server import OrderStatus, app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("status", "name"),
    [
        (OrderStatus.PENDING_PAYMENT, "待支付"),
        (OrderStatus.PAID, "已支付"),
        (OrderStatus.SHIPPED, "已发货"),
        (OrderStatus.COMPLETED, "已完成"),
        (OrderStatus.CANCELLED, "已取消"),
        (OrderStatus.REFUNDED, "已退款"),
    ],
)
def test_order_status_response(client, status, name):
    before = datetime.now(timezone.utc)
    with patch("server.random.choice", return_value=status):
        response = client.get("/api/orders/status", params={"order_no": "ORDER_DEMO_001"})
    after = datetime.now(timezone.utc)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["order_no"] == "ORDER_DEMO_001"
    assert body["status"] == status.value
    assert body["status_name"] == name
    assert body["mock"] is True
    queried_at = datetime.fromisoformat(body["queried_at"].replace("Z", "+00:00"))
    assert queried_at.utcoffset().total_seconds() == 0
    assert before <= queried_at <= after


def test_same_order_is_sampled_for_each_request(client):
    with patch(
        "server.random.choice",
        side_effect=[OrderStatus.PAID, OrderStatus.PAID, OrderStatus.SHIPPED],
    ) as choose:
        responses = [
            client.get("/api/orders/status", params={"order_no": "ORDER_DEMO_001"})
            for _ in range(3)
        ]

    assert [response.json()["status"] for response in responses] == ["PAID", "PAID", "SHIPPED"]
    assert choose.call_count == 3


@pytest.mark.parametrize("order_no", [None, "", " ", "ORDER DEMO", "订单001", "_ORDER", "A" * 65, "A\n"])
def test_invalid_order_number(client, order_no):
    params = {} if order_no is None else {"order_no": order_no}
    response = client.get("/api/orders/status", params=params)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "order_no"]


@pytest.mark.parametrize("order_no", ["1", "A" * 64, "Trade_2026-001"])
def test_valid_order_number_boundaries(client, order_no):
    response = client.get("/api/orders/status", params={"order_no": order_no})
    assert response.status_code == 200
    assert response.json()["order_no"] == order_no
    assert response.json()["status"] in {status.value for status in OrderStatus}


def test_health_and_openapi(client):
    assert client.get("/health").json() == {"status": "ok", "service": "trade-system"}
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    parameter = schema["paths"]["/api/orders/status"]["get"]["parameters"][0]
    assert parameter["name"] == "order_no"
    assert parameter["required"] is True
    assert set(schema["components"]["schemas"]["OrderStatus"]["enum"]) == {
        status.value for status in OrderStatus
    }
