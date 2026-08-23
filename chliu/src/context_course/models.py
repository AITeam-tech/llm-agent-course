from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Message:
    """一条历史消息；相关性只能由宿主或实测记录标注。"""

    role: str
    content: str
    turn: int
    relevance: Optional[str] = None

    def is_explicitly_irrelevant(self) -> bool:
        return self.relevance == "irrelevant"


@dataclass(frozen=True)
class ToolResult:
    """由宿主产生的工具结果；模块不会从用户文本自行推导结果。"""

    tool_name: str
    resource_id: str
    payload: Dict[str, str]
    obtained_turn: int
    expires_after_turn: Optional[int] = None
    source: str = "host"
    relevance: Optional[str] = None

    def is_current_at(self, turn: int) -> bool:
        return self.expires_after_turn is None or turn <= self.expires_after_turn

    def is_explicitly_irrelevant(self) -> bool:
        return self.relevance == "irrelevant"


@dataclass(frozen=True)
class ContextConflict:
    """上下文中检测到的冲突；冲突信息不会覆盖已确认事实。"""

    field: str
    trusted_value: str
    incoming_value: str
    reason: str


@dataclass
class TaskState:
    """由宿主维护的任务状态，候选信息和确认信息必须分开保存。"""

    task: Optional[str] = None
    status: Optional[str] = None
    confirmed_resource_id: Optional[str] = None
    missing_fields: List[str] = field(default_factory=list)
    confirmed_facts: Dict[str, str] = field(default_factory=dict)
    candidate_resource_id: Optional[str] = None
    candidate_turn: Optional[int] = None
    last_updated_turn: Optional[int] = None

    def update(
        self, task: Optional[str], status: Optional[str], confirmed_facts: Dict[str, str], turn: Optional[int] = None
    ) -> None:
        self.task = task
        self.status = status
        self.confirmed_facts = dict(confirmed_facts)
        self.confirmed_resource_id = confirmed_facts.get("resource_id")
        self.last_updated_turn = turn

    def register_candidate(self, resource_id: str, turn: int) -> Optional[ContextConflict]:
        self.candidate_resource_id = resource_id
        self.candidate_turn = turn
        if self.confirmed_resource_id and resource_id != self.confirmed_resource_id:
            return ContextConflict(
                field="resource_id",
                trusted_value=self.confirmed_resource_id,
                incoming_value=resource_id,
                reason="新候选订单与已确认订单不一致，等待宿主复核",
            )
        return None

    def confirm_resource(
        self, resource_id: str, status: str, confirmed_facts: Dict[str, str], turn: int
    ) -> None:
        facts = dict(confirmed_facts)
        facts["resource_id"] = resource_id
        self.update(self.task or "order_service", status, facts, turn)
        self.candidate_resource_id = None
        self.candidate_turn = None
