from ecommerce_mcp_skill.domain import evaluate_unshipped_order, list_customer_orders
from ecommerce_mcp_skill.skill_agent import (
    choose_order,
    load_skill_text,
    render_voice_reply,
    skill_description,
)


def test_load_skill_text_includes_entry_and_references() -> None:
    text = load_skill_text()

    assert "未发货处理 SOP" in text
    assert "发货前退款规则" in text


def test_skill_description_reads_frontmatter_description() -> None:
    text = load_skill_text()

    assert skill_description(text).startswith("当用户询问")


def test_choose_order_prefers_unshipped_order_when_message_is_ambiguous() -> None:
    orders = [order.model_dump() for order in list_customer_orders("C001").orders]

    assert choose_order(orders, "为什么我昨天买的东西还没发货？")["order_id"] == "O20260725001"


def test_render_voice_reply_uses_evaluation_facts() -> None:
    evaluation = evaluate_unshipped_order("C001", "O20260725001").model_dump()

    reply = render_voice_reply(evaluation)

    assert "降噪蓝牙耳机" in reply
    assert "华东仓调拨" in reply
    assert "申请退款" in reply
