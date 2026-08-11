from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ch04_rag.ingest import load_markdown_documents
from ch04_rag.retrieval import HybridRetriever

from .conftest import FailingReranker, FakeElasticsearch, FakeEmbeddings, FakeReranker


class RecordingEmbeddings(FakeEmbeddings):
    def __init__(self):
        self.queries: list[str] = []
        self.documents: list[str] = []

    def embed_documents(self, texts) -> list[list[float]]:
        self.documents = list(texts)
        return super().embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return super().embed_query(text)


class RecordingReranker(FakeReranker):
    def __init__(self):
        self.queries: list[str] = []

    def rerank(self, query: str, passages) -> list[float]:
        self.queries.append(query)
        return super().rerank(query, passages)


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
    hits, mode, warning = retriever.search("预售商品 支付尾款 发货规则", product_type="presale")

    assert result.indexed_documents == 3
    assert result.indexed_chunks >= 3
    assert mode == "hybrid_server_rrf"
    assert warning is None
    assert hits[0].product_type == "presale"
    assert "7 天内" in hits[0].content
    assert [fragment.section_path for fragment in hits[0].fragments] == [
        "预售商品发货规则 > 发货时间",
    ]
    assert hits[0].source_version


def test_reindex_writes_fragment_provenance_without_embedding_it(settings):
    embeddings = RecordingEmbeddings()
    client = FakeElasticsearch()
    retriever = HybridRetriever(
        settings,
        embeddings=embeddings,
        reranker=FakeReranker(),
        client=client,
    )

    retriever.reindex(_documents(), full_rebuild=True)

    stored = next(iter(client.documents[settings.elasticsearch_index].values()))
    assert stored["source_version"]
    assert stored["fragments"]
    assert stored["section_paths"] == list(
        dict.fromkeys(fragment["section_path"] for fragment in stored["fragments"])
    )
    assert all(
        set(fragment) == {"section_path", "content_span", "source_span"}
        for fragment in stored["fragments"]
    )
    assert "section_path" not in stored
    assert "source_span" not in stored
    assert "source_spans" not in stored

    mappings = client.mappings[settings.elasticsearch_index]["properties"]
    assert mappings["fragments"] == {"type": "object", "enabled": False}
    assert mappings["section_paths"] == {"type": "text"}

    assert embeddings.documents
    assert all("source_span" not in text and "content_span" not in text for text in embeddings.documents)
    assert all("product_type:" not in text for text in embeddings.documents)
    presale_text = next(text for text in embeddings.documents if "7 天内" in text)
    assert presale_text.count("7 天内") == 1


def test_retrieval_keeps_two_complementary_chunks_from_one_document(settings):
    retriever = HybridRetriever(
        settings,
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
        client=FakeElasticsearch(),
    )
    items = [
        {
            "_source": {
                "chunk_id": "doc:1",
                "document_id": "doc",
                "title": "规则",
                "content": "条件",
                "source_uri": "policy.md",
                "source_version": "sha256:test",
                "fragments": [
                    {
                        "section_path": "规则 > 条件",
                        "content_span": {"start": 0, "end": 2},
                        "source_span": {"start": 10, "end": 20},
                    }
                ],
            },
            "_score": 1.0,
        },
        {
            "_source": {
                "chunk_id": "doc:2",
                "document_id": "doc",
                "title": "规则",
                "content": "例外",
                "source_uri": "policy.md",
                "source_version": "sha256:test",
                "fragments": [
                    {
                        "section_path": "规则 > 例外",
                        "content_span": {"start": 0, "end": 2},
                        "source_span": {"start": 30, "end": 40},
                    }
                ],
            },
            "_score": 0.9,
        },
        {
            "_source": {
                "chunk_id": "doc:3",
                "document_id": "doc",
                "title": "规则",
                "content": "重复",
                "source_uri": "policy.md",
                "source_version": "sha256:test",
                "fragments": [],
            },
            "_score": 0.8,
        },
    ]

    hits = retriever._to_hits(items, "test", 4)

    assert [hit.chunk_id for hit in hits] == ["doc:1", "doc:2"]
    assert hits[1].fragments[0].source_span == (30, 40)


def test_hybrid_retrieval_keeps_rrf_results_when_reranker_is_down(settings):
    retriever = HybridRetriever(
        settings,
        embeddings=FakeEmbeddings(),
        reranker=FailingReranker(),
        client=FakeElasticsearch(),
    )
    retriever.reindex(_documents(), full_rebuild=True)
    hits, mode, warning = retriever.search("预售商品 发货时间", product_type="presale")

    assert hits
    assert mode == "hybrid_server_rrf_reranker_unavailable"
    assert warning == "test reranker unavailable"


def test_hybrid_retrieval_uses_the_same_query_for_embedding_and_reranking(settings):
    embeddings = RecordingEmbeddings()
    reranker = RecordingReranker()
    retriever = HybridRetriever(
        settings,
        embeddings=embeddings,
        reranker=reranker,
        client=FakeElasticsearch(),
    )
    retriever.reindex(_documents(), full_rebuild=True)

    retriever.search("定制商品发货时间", product_type=None)

    assert embeddings.queries == ["定制商品发货时间"]
    assert reranker.queries == ["定制商品发货时间"]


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


def test_search_expands_context_with_sibling_chunks(settings):
    """命中 chunk 后，expanded_context 应包含前后兄弟 chunk 的内容（窗口扩展）。"""
    retriever = HybridRetriever(
        settings,
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
        client=FakeElasticsearch(),
    )
    retriever.reindex(_documents(), full_rebuild=True)
    hits, mode, warning = retriever.search(
        "预售商品 支付尾款 发货规则", product_type="presale"
    )

    assert hits
    # content 仍是命中 chunk 自身（精确溯源用）
    assert "7 天内" in hits[0].content
    # context 由命中 + 兄弟 chunk 拼成，包含相邻 chunk 的内容
    assert "48 小时发货承诺" in hits[0].expanded_context
    assert len(hits[0].expanded_context) > len(hits[0].content)
    assert mode == "hybrid_server_rrf"


def test_context_falls_back_to_content_when_chunk_no_missing(settings):
    """_source 缺少 chunk_no 时，expanded_context 回退到 content，不报错。"""
    retriever = HybridRetriever(
        settings,
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
        client=FakeElasticsearch(),
    )
    items = [
        {
            "_source": {
                "chunk_id": "doc:1",
                "document_id": "doc",
                "title": "规则",
                "content": "条件内容",
                "source_uri": "policy.md",
                "source_version": "sha256:test",
                "fragments": [],
            },
            "_score": 1.0,
        }
    ]

    hits = retriever._to_hits(items, "test", 4)

    assert len(hits) == 1
    assert hits[0].content == "条件内容"
    assert hits[0].expanded_context == "条件内容"


def test_context_window_zero_disables_expansion(settings):
    """context_window=0 时关闭窗口扩展，expanded_context 等于 content。"""
    from dataclasses import replace as _replace
    retriever = HybridRetriever(
        _replace(settings, context_window=0),
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
        client=FakeElasticsearch(),
    )
    retriever.reindex(_documents(), full_rebuild=True)
    hits, _, _ = retriever.search(
        "预售商品 支付尾款 发货规则", product_type="presale"
    )

    assert hits
    assert hits[0].expanded_context == hits[0].content
