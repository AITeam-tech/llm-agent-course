from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .models import ConversationTurn


SYNONYM_RULES: tuple[tuple[str, str], ...] = (
    ("啥时候发", "发货时间"),
    ("什么时候发", "发货时间"),
    ("多久发货", "发货时效"),
    ("多久能发", "发货时效"),
    ("发货要多久", "发货时效"),
    ("尾款", "支付尾款"),
    ("预售", "预售商品"),
    ("现货", "现货商品"),
)


@dataclass(frozen=True)
class OptimizedQuery:
    original_query: str
    expanded_queries: list[str]


class QueryOptimizer:
    """A deterministic, inspectable alternative to LLM query rewriting."""

    def optimize(
        self, message: str, history: Sequence[ConversationTurn]
    ) -> OptimizedQuery:
        original = message.strip()
        normalized = self._normalize_terms(original)
        contextual = self._add_context(normalized, history)
        candidates = [original, normalized, contextual]
        if "发货" in contextual or "发货" in normalized:
            candidates.append(f"{contextual} 发货规则")
        if "预售商品" in contextual:
            candidates.append("预售商品 支付尾款 发货时间")
        return OptimizedQuery(
            original_query=original,
            expanded_queries=_unique_nonempty(candidates),
        )

    def _normalize_terms(self, text: str) -> str:
        normalized = text
        for source, target in SYNONYM_RULES:
            normalized = normalized.replace(source, target)
        return normalized

    def _add_context(self, query: str, history: Sequence[ConversationTurn]) -> str:
        if not _has_reference(query):
            return query
        prior_user_messages = [turn.content for turn in history if turn.role == "user"]
        if not prior_user_messages:
            return query
        context = prior_user_messages[-1]
        return f"{context} {query}"[:2000]


def _has_reference(text: str) -> bool:
    return any(token in text for token in ("这个", "那个", "它", "那", "多久", "什么时候"))


def _unique_nonempty(items: Sequence[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = " ".join(item.split())
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
