"""把真实订单工具的已验证返回写入上下文。"""

from __future__ import annotations

from .models import ToolResult
from .order_port import VerifiedOrder
from .session import ConversationContext


def apply_verified_order(context: ConversationContext, order: VerifiedOrder, turn: int) -> None:
    """由真实订单适配器调用；未验证的 ASR 文本不得调用此函数。"""
    context.confirm_order(order.resource_id, order.status, order.confirmed_facts, turn)
    context.record_tool_result(
        ToolResult(
            tool_name="order.lookup",
            resource_id=order.resource_id,
            payload={"status": order.status, **order.confirmed_facts},
            obtained_turn=turn,
            expires_after_turn=order.expires_after_turn,
            source="verified_order_tool",
        )
    )
