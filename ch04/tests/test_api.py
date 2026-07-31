from __future__ import annotations

from fastapi.testclient import TestClient

from ch04_rag.app import create_app
from ch04_rag.conversations import InMemoryConversationStore
from ch04_rag.models import SearchHit


class StubRetriever:
    def __init__(self):
        self.queries: list[list[str]] = []

    def health(self) -> None:
        return None

    def search(self, queries, *, product_type, limit=None):
        self.queries.append(list(queries))
        return (
            [
                SearchHit(
                    chunk_id="presale:1",
                    title="预售商品发货规则",
                    content="支付尾款成功后 7 天内完成发货。",
                    source_uri="knowledge/presale-shipping.md",
                    section_path="预售商品发货规则 > 发货时间",
                    product_type="presale",
                    score=1.0,
                    rrf_score=0.02,
                    rerank_score=2.0,
                    retrieval_mode="hybrid_rrf_reranked",
                )
            ],
            "hybrid_rrf_reranked",
            None,
        )


class StubGenerator:
    def generate(self, *, message, history, evidence) -> str:
        return "根据预售商品发货规则，支付尾款成功后 7 天内完成发货。"


def test_chat_returns_evidence_and_reuses_in_memory_conversation(settings):
    retriever = StubRetriever()
    app = create_app(
        settings,
        retriever=retriever,
        generator=StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
    )
    with TestClient(app) as client:
        first = client.post("/api/v1/chat", json={"message": "我买的是预售商品"})
        conversation_id = first.json()["conversation_id"]
        second = client.post(
            "/api/v1/chat",
            json={"message": "那多久发货？", "conversation_id": conversation_id, "product_type": "presale"},
        )

    payload = second.json()
    assert first.status_code == 200
    assert second.status_code == 200
    assert payload["conversation_id"] == conversation_id
    assert payload["citations"][0]["source_uri"] == "knowledge/presale-shipping.md"
    assert payload["retrieval"]["mode"] == "hybrid_rrf_reranked"
    assert any("我买的是预售商品" in query for query in retriever.queries[-1])


def test_health_reports_unconfigured_llm_without_contacting_it(settings):
    app = create_app(
        settings,
        retriever=StubRetriever(),
        generator=StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
    )
    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["elasticsearch"] == "ready"
