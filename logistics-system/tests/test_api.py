from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from server import LogisticsStatus, app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "logistics-system"}


@pytest.mark.parametrize(
    ("status", "status_name"),
    [
        (LogisticsStatus.PENDING_PICKUP, "待揽收"),
        (LogisticsStatus.PICKED_UP, "已揽收"),
        (LogisticsStatus.IN_TRANSIT, "运输中"),
        (LogisticsStatus.OUT_FOR_DELIVERY, "派送中"),
        (LogisticsStatus.DELIVERED, "已签收"),
        (LogisticsStatus.EXCEPTION, "物流异常"),
    ],
)
def test_status_response_contract(client, status, status_name):
    before = datetime.now(timezone.utc)
    with patch("server.random.choice", return_value=status) as choose:
        response = client.get(
            "/api/logistics/status",
            params={"logistics_no": "SF_DEMO_001", "order_no": "ORDER_DEMO_001"},
        )
    after = datetime.now(timezone.utc)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert set(payload) == {
        "logistics_no", "order_no", "status", "status_name", "queried_at", "mock"
    }
    assert payload["logistics_no"] == "SF_DEMO_001"
    assert payload["order_no"] == "ORDER_DEMO_001"
    assert payload["status"] == status.value
    assert payload["status_name"] == status_name
    assert payload["mock"] is True
    queried_at = datetime.fromisoformat(payload["queried_at"])
    assert queried_at.utcoffset() == timedelta(0)
    assert before <= queried_at <= after
    choose.assert_called_once_with(tuple(LogisticsStatus))


def test_order_number_is_optional(client):
    response = client.get("/api/logistics/status", params={"logistics_no": "SF_DEMO_001"})
    assert response.status_code == 200
    assert response.json()["order_no"] is None


def test_status_is_selected_for_every_request_including_repeats(client):
    statuses = [
        LogisticsStatus.DELIVERED,
        LogisticsStatus.DELIVERED,
        LogisticsStatus.PENDING_PICKUP,
    ]
    with patch("server.random.choice", side_effect=statuses) as choose:
        responses = [
            client.get("/api/logistics/status", params={"logistics_no": "SF_DEMO_001"})
            for _ in statuses
        ]
    assert all(response.status_code == 200 for response in responses)
    assert [response.json()["status"] for response in responses] == [
        status.value for status in statuses
    ]
    assert choose.call_count == len(statuses)


@pytest.mark.parametrize("identifier", ["A", "9", "SF_demo-001", "A" * 64])
def test_valid_identifier_boundaries(client, identifier):
    response = client.get(
        "/api/logistics/status",
        params={"logistics_no": identifier, "order_no": identifier},
    )
    assert response.status_code == 200
    assert response.json()["logistics_no"] == identifier
    assert response.json()["order_no"] == identifier


def test_logistics_number_is_required(client):
    response = client.get("/api/logistics/status", params={"order_no": "ORDER_DEMO_001"})
    assert response.status_code == 422
    assert ["query", "logistics_no"] in [error["loc"] for error in response.json()["detail"]]


@pytest.mark.parametrize("field", ["logistics_no", "order_no"])
@pytest.mark.parametrize("identifier", ["", "A" * 65, " SF1", "SF 1", "SF1\n", "_SF1", "-SF1", "SF/1", "物流001"])
def test_invalid_identifiers_are_rejected(client, field, identifier):
    params = {"logistics_no": "SF_DEMO_001", "order_no": "ORDER_DEMO_001"}
    params[field] = identifier
    with patch("server.random.choice") as choose:
        response = client.get("/api/logistics/status", params=params)
    assert response.status_code == 422
    assert ["query", field] in [error["loc"] for error in response.json()["detail"]]
    choose.assert_not_called()


def test_openapi_and_interactive_documentation(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "物流系统模拟接口"
    operation = schema["paths"]["/api/logistics/status"]["get"]
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}
    assert parameters["logistics_no"]["required"] is True
    assert parameters["order_no"]["required"] is False
    assert "200" in operation["responses"]
    assert client.get("/docs").status_code == 200
