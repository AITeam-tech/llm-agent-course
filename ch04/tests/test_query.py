from __future__ import annotations

from ch04_rag.models import ConversationTurn
from ch04_rag.query import QueryOptimizer


def test_query_optimizer_keeps_original_and_adds_shipping_terms():
    result = QueryOptimizer().optimize("预售啥时候发", [])

    assert result.expanded_queries[0] == "预售啥时候发"
    assert any("预售商品" in query for query in result.expanded_queries)
    assert any("发货时间" in query for query in result.expanded_queries)


def test_query_optimizer_uses_prior_user_message_for_references():
    result = QueryOptimizer().optimize(
        "那多久发货？",
        [ConversationTurn(role="user", content="我买的是预售商品")],
    )

    assert any("我买的是预售商品" in query for query in result.expanded_queries)
