from __future__ import annotations

from dataclasses import dataclass, field


Message = dict[str, str]


@dataclass
class SessionData:
    """会话只保存可供模型继续对话的消息，不保存业务任务状态。"""

    messages: list[Message] = field(default_factory=list)
