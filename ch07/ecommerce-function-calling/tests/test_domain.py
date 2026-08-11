from ecommerce_function_calling.domain import BusinessError, query_orders


def test_query_orders_by_date_returns_minimal_fields() -> None:
    result = query_orders("C001", ordered_date="2026-07-25")

    assert result.total == 1
    assert result.orders[0].order_id == "O20260725001"
    assert "settlement_price" not in result.orders[0].model_dump()
    assert "risk_tag" not in result.orders[0].model_dump()


def test_query_orders_does_not_cross_customer_boundary() -> None:
    result = query_orders("C001", product_keyword="充电宝")

    assert result.orders == []
    assert result.total == 0


def test_query_foreign_order_returns_safe_error() -> None:
    try:
        query_orders("C001", order_id="O20260725003")
    except BusinessError as exc:
        assert str(exc) == "未找到该订单，或当前客户无权访问"
    else:
        raise AssertionError("Expected BusinessError")
