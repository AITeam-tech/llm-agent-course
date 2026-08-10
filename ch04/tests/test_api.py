from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from ch04_rag.app import create_app
from ch04_rag.conversations import InMemoryConversationStore
from ch04_rag.models import ChunkFragment, SearchHit
from ch04_rag.query import QueryOptimizer


class StubRetriever:
    def __init__(self):
        self.queries: list[str] = []

    def health(self) -> None:
        return None

    def search(self, query, *, product_type, limit=None):
        self.queries.append(query)
        return (
            [
                SearchHit(
                    chunk_id="presale:1",
                    title="预售商品发货规则",
                    content="支付尾款成功后 7 天内完成发货。",
                    source_uri="knowledge/presale-shipping.md",
                    source_version="sha256:test",
                    product_type="presale",
                    score=1.0,
                    rrf_score=0.02,
                    rerank_score=2.0,
                    retrieval_mode="hybrid_server_rrf",
                    fragments=[
                        ChunkFragment(
                            section_path="预售商品发货规则 > 发货时间",
                            content_span=(0, 18),
                            source_span=(151, 169),
                        )
                    ],
                )
            ],
            "hybrid_server_rrf",
            None,
        )


class StubGenerator:
    def generate(self, *, message, history, evidence) -> str:
        return "根据预售商品发货规则，支付尾款成功后 7 天内完成发货。"


class StubQueryRewriter:
    def rewrite(self, *, message, history) -> str:
        if message == "那多久发货？":
            return "预售商品发货时间"
        return message


def test_chat_returns_evidence_and_reuses_in_memory_conversation(settings):
    retriever = StubRetriever()
    app = create_app(
        settings,
        retriever=retriever,
        generator=StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
        optimizer=QueryOptimizer(rewriter=StubQueryRewriter()),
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
    citation = payload["citations"][0]
    assert citation["source_uri"] == "knowledge/presale-shipping.md"
    assert citation["source_version"] == "sha256:test"
    assert citation["fragments"] == [
        {
            "section_path": "预售商品发货规则 > 发货时间",
            "content_span": [0, 18],
            "source_span": [151, 169],
        }
    ]
    assert payload["retrieval"]["mode"] == "hybrid_server_rrf"
    assert payload["retrieval"]["original_query"] == "那多久发货？"
    assert payload["retrieval"]["search_query"] == "预售商品发货时间"
    assert retriever.queries[-1] == "预售商品发货时间"


def test_health_reports_unconfigured_llm_without_contacting_it(settings):
    app = create_app(
        settings,
        retriever=StubRetriever(),
        generator=StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
        optimizer=QueryOptimizer(),
    )
    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["elasticsearch"] == "ready"


def test_chat_uses_configured_product_type_registry(settings):
    app = create_app(
        replace(settings, product_types=frozenset({"digital"})),
        retriever=StubRetriever(),
        generator=StubGenerator(),
        conversations=InMemoryConversationStore(max_turns=6),
        optimizer=QueryOptimizer(),
    )
    with TestClient(app) as client:
        accepted = client.post(
            "/api/v1/chat",
            json={"message": "什么时候发货", "product_type": "digital"},
        )
        rejected = client.post(
            "/api/v1/chat",
            json={"message": "什么时候发货", "product_type": "presale"},
        )

    assert accepted.status_code == 200
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Unsupported product_type"
