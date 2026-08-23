from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Message:
    role: str
    content: str
    turn: int


@dataclass(frozen=True)
class ToolResult:
    """由宿主产生的工具结果；模块不会从用户文本自行推导结果。"""

    tool_name: str
    resource_id: str
    payload: Dict[str, str]
    obtained_turn: int
    expires_after_turn: Optional[int] = None

    def is_current_at(self, turn: int) -> bool:
        return self.expires_after_turn is None or turn <= self.expires_after_turn


@dataclass
class TaskState:
    task: Optional[str] = None
    status: Optional[str] = None
    confirmed_resource_id: Optional[str] = None
    missing_fields: List[str] = field(default_factory=list)
    confirmed_facts: Dict[str, str] = field(default_factory=dict)

    def update(self, task: Optional[str], status: Optional[str], confirmed_facts: Dict[str, str]) -> None:
        self.task = task
        self.status = status
        self.confirmed_facts = dict(confirmed_facts)
        self.confirmed_resource_id = confirmed_facts.get("resource_id")
