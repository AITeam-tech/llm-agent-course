"""订单工具的可信边界。

课程不提供假订单服务。接入真实订单系统时，由宿主实现 OrderLookupPort，
并且只在完成身份、订单归属等校验后调用 ConversationContext.confirm_order。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Protocol


@dataclass(frozen=True)
class VerifiedOrder:
    resource_id: str
    status: str
    confirmed_facts: Dict[str, str]
    expires_after_turn: Optional[int] = None


class OrderLookupPort(Protocol):
    """真实订单服务的适配接口；实现由业务宿主提供。"""

    async def lookup_verified_order(self, resource_id: str) -> VerifiedOrder:
        ...
