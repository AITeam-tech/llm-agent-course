from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol, Sequence

from .models import ConversationTurn


class QueryRewriteUnavailableError(RuntimeError):
    pass


class QueryRewriter(Protocol):
    def rewrite(
        self, *, message: str, history: Sequence[ConversationTurn]
    ) -> str: ...


@dataclass(frozen=True)
class OptimizedQuery:
    original_query: str
    search_query: str


def _validate_rewrite(
    query: str,
    search_query: str,
    *,
    protected_entity_patterns: Sequence[str] = (),
) -> bool:
    """Validate only explicitly configured immutable entity spans."""
    for pattern in protected_entity_patterns:
        try:
            entities = [match.group(0) for match in re.finditer(pattern, query)]
        except re.error as exc:
            raise ValueError(f"Invalid protected entity pattern: {pattern}") from exc
        if any(entity not in search_query for entity in entities):
            return False
    return True


class QueryOptimizer:
    """Builds one canonical query for retrieval and reranking."""

    def __init__(
        self,
        *,
        rewriter: QueryRewriter | None = None,
        protected_entity_patterns: Sequence[str] = (),
    ):
        self.rewriter = rewriter
        self.protected_entity_patterns = tuple(protected_entity_patterns)

    def optimize(
        self, message: str, history: Sequence[ConversationTurn]
    ) -> OptimizedQuery:
        original = message.strip()
        if not self.rewriter:
            return OptimizedQuery(original_query=original, search_query=original)

        try:
            rewritten = self.rewriter.rewrite(message=original, history=history)
        except QueryRewriteUnavailableError:
            rewritten = original

        search_query = " ".join(rewritten.split())
        if not search_query:
            return OptimizedQuery(original_query=original, search_query=original)

        # 保真校验：改写结果丢失关键实体时回退到原始 Query
        if not _validate_rewrite(
            original,
            search_query,
            protected_entity_patterns=self.protected_entity_patterns,
        ):
            return OptimizedQuery(original_query=original, search_query=original)

        return OptimizedQuery(
            original_query=original,
            search_query=search_query,
        )
