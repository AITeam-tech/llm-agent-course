from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ch04_rag.ingest import load_markdown_documents
from ch04_rag.retrieval import HybridRetriever

from .conftest import FailingReranker, FakeElasticsearch, FakeEmbeddings, FakeReranker


def _documents() -> list:
    root = Path(__file__).resolve().parents[1] / "knowledge"
    return load_markdown_documents(sorted(root.glob("*.md")))


def test_hybrid_retrieval_indexes_and_filters_product_type(settings):
    retriever = HybridRetriever(
        settings,
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
        client=FakeElasticsearch(),
    )
    result = retriever.reindex(_documents(), full_rebuild=True)
    hits, mode, warning = retriever.search(
        ["预售商品 发货时间", "预售商品 支付尾款 发货规则"],
        product_type="presale",
    )

    assert result.indexed_documents == 3
    assert result.indexed_chunks >= 3
    assert mode == "hybrid_rrf_reranked"
    assert warning is None
    assert hits[0].product_type == "presale"
    assert "7 天内" in hits[0].content


def test_hybrid_retrieval_keeps_rrf_results_when_reranker_is_down(settings):
    retriever = HybridRetriever(
        settings,
        embeddings=FakeEmbeddings(),
        reranker=FailingReranker(),
        client=FakeElasticsearch(),
    )
    retriever.reindex(_documents(), full_rebuild=True)
    hits, mode, warning = retriever.search(["预售商品 发货时间"], product_type="presale")

    assert hits
    assert mode == "hybrid_rrf_reranker_unavailable"
    assert warning == "test reranker unavailable"


def test_hybrid_retriever_passes_basic_auth_for_serverless(settings, monkeypatch):
    calls = {}
    client = object()

    def create_client(url, **kwargs):
        calls["url"] = url
        calls["kwargs"] = kwargs
        return client

    monkeypatch.setattr("ch04_rag.retrieval.Elasticsearch", create_client)
    retriever = HybridRetriever(
        replace(
            settings,
            elasticsearch_url="https://example.elasticsearch.aliyuncs.com",
            elasticsearch_username="serverless-user",
            elasticsearch_password="serverless-password",
        ),
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
    )

    assert retriever.client is client
    assert calls == {
        "url": "https://example.elasticsearch.aliyuncs.com",
        "kwargs": {
            "request_timeout": 30,
            "max_retries": 3,
            "retry_on_timeout": True,
            "basic_auth": ("serverless-user", "serverless-password"),
        },
    }
