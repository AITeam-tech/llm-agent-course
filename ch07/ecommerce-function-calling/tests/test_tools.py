import json

from ecommerce_function_calling.tools import ToolContext, execute_tool


CONTEXT = ToolContext(customer_id="C001")


def test_execute_tool_uses_host_customer_context() -> None:
    payload = json.loads(
        execute_tool("query_order", {"ordered_date": "2026-07-25"}, CONTEXT)
    )

    assert payload["ok"] is True
    assert payload["data"]["orders"][0]["order_id"] == "O20260725001"


def test_execute_tool_rejects_model_supplied_customer_id() -> None:
    payload = json.loads(
        execute_tool(
            "query_order",
            {"ordered_date": "2026-07-25", "customer_id": "C002"},
            CONTEXT,
        )
    )

    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"


def test_execute_tool_returns_structured_error_for_invalid_json() -> None:
    payload = json.loads(execute_tool("query_order", "{bad json", CONTEXT))

    assert payload == {
        "ok": False,
        "error": {"code": "INVALID_JSON", "message": "工具参数不是合法 JSON"},
    }


def test_execute_tool_rejects_unknown_tool() -> None:
    payload = json.loads(execute_tool("delete_order", {}, CONTEXT))

    assert payload["ok"] is False
    assert payload["error"]["code"] == "UNKNOWN_TOOL"
