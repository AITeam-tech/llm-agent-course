from __future__ import annotations

from ch04_rag.llm import OpenAIQueryRewriter
from ch04_rag.models import ConversationTurn
from ch04_rag.query import QueryOptimizer, QueryRewriteUnavailableError


class StubQueryRewriter:
    def __init__(self, search_query: str):
        self.search_query = search_query
        self.calls: list[tuple[str, list[ConversationTurn]]] = []

    def rewrite(self, *, message: str, history: list[ConversationTurn]) -> str:
        self.calls.append((message, history))
        return self.search_query


class FailingQueryRewriter:
    def rewrite(self, *, message: str, history: list[ConversationTurn]) -> str:
        raise QueryRewriteUnavailableError("test query rewriter unavailable")


class StubResponse:
    def __init__(self, content: str):
        self.content = content


class StubModel:
    def __init__(self, content: str):
        self.content = content

    def invoke(self, messages) -> StubResponse:
        return StubResponse(self.content)


def test_query_optimizer_uses_one_llm_generated_search_query():
    rewriter = StubQueryRewriter("定制商品发货时间")
    history = [ConversationTurn(role="user", content="预售商品什么时候发货？")]

    result = QueryOptimizer(rewriter=rewriter).optimize("那定制呢？", history)

    assert result.original_query == "那定制呢？"
    assert result.search_query == "定制商品发货时间"
    assert rewriter.calls == [("那定制呢？", history)]


def test_query_optimizer_uses_original_query_when_rewriter_is_unavailable():
    result = QueryOptimizer(rewriter=FailingQueryRewriter()).optimize(
        "预售啥时候发？", []
    )

    assert result.original_query == "预售啥时候发？"
    assert result.search_query == "预售啥时候发？"


def test_openai_query_rewriter_parses_json_response(settings):
    rewriter = OpenAIQueryRewriter(settings)
    rewriter._model = StubModel('```json\n{"search_query": "定制商品发货时间"}\n```')

    query = rewriter.rewrite(
        message="那定制呢？",
        history=[ConversationTurn(role="user", content="预售商品什么时候发货？")],
    )

    assert query == "定制商品发货时间"
