from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from langchain_core.messages import BaseMessage

from long_term_memory_demo.memory import (
    MemoryNotFoundError,
    MemoryOwnershipError,
)
from long_term_memory_demo.models import (
    MemoryCandidate,
    MemoryMutation,
    MemoryRecord,
    MemoryStatus,
)


class FakeMemoryBackend:
    def __init__(self) -> None:
        self.records: dict[str, dict[str, MemoryRecord]] = {}
        self.fail_search = False
        self.fail_write = False
        self._sequence = 0

    def search(self, query: str, *, user_id: str) -> list[MemoryRecord]:
        if self.fail_search:
            from long_term_memory_demo.memory import MemoryUnavailableError

            raise MemoryUnavailableError("search unavailable")
        return [
            replace(item, score=0.92) for item in self.records.get(user_id, {}).values()
        ]

    def list(
        self, *, user_id: str, memory_key: str | None = None
    ) -> list[MemoryRecord]:
        values = list(self.records.get(user_id, {}).values())
        if memory_key:
            values = [item for item in values if item.memory_key == memory_key]
        return values

    def apply_candidates(
        self,
        *,
        user_id: str,
        candidates: Sequence[MemoryCandidate],
        source_thread_id: str | None = None,
        observed_at: datetime | None = None,
    ) -> list[MemoryMutation]:
        if self.fail_write:
            raise RuntimeError("write unavailable")
        bucket = self.records.setdefault(user_id, {})
        events = []
        for candidate in candidates:
            existing = bucket.get(candidate.memory_key)
            if candidate.action == "DELETE":
                if existing:
                    del bucket[candidate.memory_key]
                    events.append(
                        MemoryMutation(existing.id, candidate.memory_key, "DELETE")
                    )
                continue
            if existing:
                if existing.text == candidate.text:
                    events.append(
                        MemoryMutation(existing.id, candidate.memory_key, "NOOP")
                    )
                else:
                    bucket[candidate.memory_key] = replace(
                        existing,
                        text=candidate.text,
                        source_thread_id=source_thread_id,
                        observed_at=observed_at.isoformat() if observed_at else None,
                    )
                    events.append(
                        MemoryMutation(existing.id, candidate.memory_key, "UPDATE")
                    )
            else:
                self._sequence += 1
                record = MemoryRecord(
                    id=f"mem-{self._sequence}",
                    text=candidate.text,
                    memory_key=candidate.memory_key,
                    source_thread_id=source_thread_id,
                    observed_at=observed_at.isoformat() if observed_at else None,
                )
                bucket[candidate.memory_key] = record
                events.append(MemoryMutation(record.id, candidate.memory_key, "ADD"))
        return events

    def delete(self, *, user_id: str, memory_id: str) -> None:
        for owner, bucket in self.records.items():
            for key, record in list(bucket.items()):
                if record.id != memory_id:
                    continue
                if owner != user_id:
                    raise MemoryOwnershipError("wrong owner")
                del bucket[key]
                return
        raise MemoryNotFoundError("missing")

    def health(self) -> dict[str, str]:
        return {"status": "ok", "version": "8.17.0"}


class FakeAgentModel:
    _SIZE = re.compile(r"(?:穿|尺码(?:是|改成)?)[ ]*([SML])(?:[ ]*码)?", re.IGNORECASE)

    def select_business_query(self, user_message: str) -> str | None:
        business_terms = ("订单", "退款", "支付", "物流", "快递", "库存", "发货")
        return user_message if any(term in user_message for term in business_terms) else None

    def reply(
        self,
        messages: Sequence[BaseMessage],
        memories: Sequence[MemoryRecord],
        business_result: str | None,
        memory_status: MemoryStatus,
        memory_events: Sequence[MemoryMutation],
    ) -> str:
        if business_result:
            return business_result
        if memories:
            return "已参考：" + "；".join(item.text for item in memories)
        return "已收到"

    def extract_candidates(self, user_message: str) -> list[MemoryCandidate]:
        if "删除" in user_message and any(
            word in user_message for word in ("配送", "驿站", "取件")
        ):
            return [
                MemoryCandidate(
                    memory_key="preference.delivery.method",
                    action="DELETE",
                )
            ]
        candidates = []
        if "黑色" in user_message:
            candidates.append(
                MemoryCandidate(
                    memory_key="preference.clothing.color",
                    text="用户喜欢黑色衣服",
                    liked_items=("黑色",),
                )
            )
        size = self._SIZE.search(user_message)
        if size:
            candidates.append(
                MemoryCandidate(
                    memory_key="preference.clothing.top.size",
                    text=f"用户常穿 {size.group(1).upper()} 码",
                )
            )
        if "驿站" in user_message and "删除" not in user_message:
            candidates.append(
                MemoryCandidate(
                    memory_key="preference.delivery.method",
                    text="用户偏好菜鸟驿站取件",
                )
            )
        return candidates
