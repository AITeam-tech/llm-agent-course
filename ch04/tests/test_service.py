"""Tests for the service's retrieval-to-answer flow."""

from __future__ import annotations

from ch04_rag.conversations import InMemoryConversationStore
from ch04_rag.models import ChatRequest, ChunkFragment, SearchHit
from ch04_rag.service import RagChatService


def _make_hit(content: str, title: str = "规则") -> SearchHit:
    return SearchHit(
        chunk_id="test:1",
        title=title,
        content=content,
        source_uri="knowledge/test.md",
        source_version="sha256:test",
        product_type="presale",
        score=1.0,
        rrf_score=0.5,
        rerank_score=10.0,
        retrieval_mode="hybrid_server_rrf",
        fragments=[
            ChunkFragment(
                section_path="测试 > 规则",
                content_span=(0, len(content)),
                source_span=(12, 12 + len(content)),
            )
        ],
    )


class _StubRetriever:
    def __init__(self, evidence):
        self.evidence = evidence

    def search(self, query, *, product_type, limit=None):
        return self.evidence, "hybrid_server_rrf", None


class _StubGenerator:
    def generate(self, **kwargs):
        return "根据检索规则生成的答案"


def test_chat_generates_when_retrieval_returns_hits():
    service = RagChatService(
        retriever=_StubRetriever([_make_hit("预售商品 7 天内发货。")]),
        generator=_StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
    )

    response = service.chat(ChatRequest(message="预售商品支付尾款后几天发货"))

    assert response.answer == "根据检索规则生成的答案"
    assert len(response.citations) == 1
    assert response.citations[0].source_version == "sha256:test"
    assert response.citations[0].fragments == [
        ChunkFragment(
            section_path="测试 > 规则",
            content_span=(0, len("预售商品 7 天内发货。")),
            source_span=(12, 12 + len("预售商品 7 天内发货。")),
        )
    ]


def test_chat_falls_back_only_when_retrieval_is_empty():
    service = RagChatService(
        retriever=_StubRetriever([]),
        generator=_StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
    )

    response = service.chat(ChatRequest(message="退款规则是什么"))

    assert response.answer.startswith("暂未检索到")
    assert response.citations == []
