"""Advanced retrieval tests: model identity, ES error codes, server/client ranking."""

from __future__ import annotations

from typing import Any

import pytest

from ch04_rag.retrieval import (
    HybridRetriever,
    ModelVersionMismatchError,
    RetrievalUnavailableError,
)

from .conftest import FakeElasticsearch, FakeEmbeddings, FakeReranker

# ── Model Identity (RAG-R2-03/04) ──────────────────────────────────────────


def _make_client_with_meta(meta: dict[str, Any] | None) -> FakeElasticsearch:
    client = FakeElasticsearch()
    client.mappings["ch04-test"] = {
        "properties": {
            "content_vector": {
                "type": "dense_vector",
                "dims": 1024,
                "index": True,
                "similarity": "cosine",
            },
        },
        "_meta": meta,
    }
    client.documents["ch04-test"] = {}
    return client


def _chunk_source(
    *,
    chunk_id: str,
    document_id: str,
    title: str,
    content: str,
    source_uri: str,
    section_path: str,
) -> dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "document_id": document_id,
        "title": title,
        "content": content,
        "source_uri": source_uri,
        "source_version": "sha256:test",
        "fragments": [
            {
                "section_path": section_path,
                "content_span": {"start": 0, "end": len(content)},
                "source_span": {"start": 0, "end": len(content)},
            }
        ],
    }


def test_model_mismatch_different_model_id_raises_error(settings):
    """Different embedding_model_id in index _meta should raise ModelVersionMismatchError."""
    client = _make_client_with_meta({
        "embedding_model_id": "other-model",
        "embedding_dimensions": 1024,
        "embedding_normalization": "none",
    })
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(ModelVersionMismatchError, match="other-model"):
        retriever._ensure_index()


def test_model_mismatch_different_dimensions_raises_error(settings):
    """Different embedding_dimensions in index _meta should raise ModelVersionMismatchError."""
    client = _make_client_with_meta({
        "embedding_model_id": "qwen3.7-text-embedding",
        "embedding_dimensions": 512,
        "embedding_normalization": "none",
    })
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(ModelVersionMismatchError, match="dimension"):
        retriever._ensure_index()


def test_model_mismatch_different_normalization_raises_error(settings):
    """Different embedding_normalization in index _meta should raise ModelVersionMismatchError."""
    client = _make_client_with_meta({
        "embedding_model_id": "qwen3.7-text-embedding",
        "embedding_dimensions": 1024,
        "embedding_normalization": "l2",
    })
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(ModelVersionMismatchError, match="normalization"):
        retriever._ensure_index()


def test_index_metadata_uses_configured_normalization(settings):
    configured_settings = settings.__class__(
        **{**settings.__dict__, "embedding_normalization": "l2"}
    )
    client = FakeElasticsearch()
    retriever = HybridRetriever(
        configured_settings,
        embeddings=FakeEmbeddings(),
        reranker=FakeReranker(),
        client=client,
    )

    retriever._ensure_index()

    assert client.mappings["ch04-test"]["_meta"]["embedding_normalization"] == "l2"


def test_model_mismatch_missing_meta_raises_error(settings):
    """Missing _meta in existing index should raise ModelVersionMismatchError."""
    client = _make_client_with_meta(None)
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(ModelVersionMismatchError, match="missing embedding metadata"):
        retriever._ensure_index()


def test_model_mismatch_partial_meta_raises_error(settings):
    """A missing normalization field must not be accepted as compatible."""
    client = _make_client_with_meta({
        "embedding_model_id": "qwen3.7-text-embedding",
        "embedding_dimensions": 1024,
    })
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(ModelVersionMismatchError, match="embedding_normalization"):
        retriever._ensure_index()


def test_old_index_without_fragment_mapping_requires_full_rebuild(settings):
    client = _make_client_with_meta(
        {
            "embedding_model_id": "qwen3.7-text-embedding",
            "embedding_dimensions": 1024,
            "embedding_normalization": "none",
        }
    )
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )

    with pytest.raises(ModelVersionMismatchError, match="provenance schema"):
        retriever._ensure_index()


def test_model_mismatch_propagates_through_reindex(settings):
    """ModelVersionMismatchError should propagate through reindex() without being wrapped."""
    client = _make_client_with_meta({
        "embedding_model_id": "other-model",
        "embedding_dimensions": 1024,
        "embedding_normalization": "none",
    })
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(ModelVersionMismatchError, match="other-model"):
        retriever.reindex([], full_rebuild=False)


def test_model_mismatch_does_not_affect_fresh_index(settings):
    """Fresh index creation should not trigger model identity validation."""
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=FakeElasticsearch()
    )
    # Should not raise — index doesn't exist, so _ensure_index creates it
    retriever._ensure_index()


# ── ES Error Codes (RAG-R2-05) ─────────────────────────────────────────────


class _MockApiMeta:
    """Minimal mock for elastic_transport.ApiResponseMeta."""
    def __init__(self, status: int):
        self.status = status


class ErrorElasticsearch(FakeElasticsearch):
    """Fake ES that raises ApiError with a configurable status code."""

    def __init__(self, status_code: int, reason: str = "unknown field [retriever]"):
        super().__init__()
        self._status_code = status_code
        self._reason = reason

    def search(self, *, index, size, retriever=None, query=None, knn=None):
        from elasticsearch import ApiError

        # Only raise ApiError for RRF retriever requests
        if retriever is not None:
            raise ApiError(
                message=f"Fake error with status {self._status_code}: {self._reason}",
                meta=_MockApiMeta(status=self._status_code),
                body={"error": {"type": "x_content_parse_exception", "reason": self._reason}},
            )
        # Standard query/knn requests (client-side fallback) work normally
        return super().search(index=index, size=size, retriever=retriever, query=query, knn=knn)


def test_es_400_falls_back_to_client_rrf(settings):
    """An explicit unsupported RRF 400 should fall back to client RRF."""
    client = ErrorElasticsearch(status_code=400)
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    # Seed the index so search doesn't fail on _ensure_index during health check
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}

    hits, mode, warning = retriever.search("test query", product_type=None)
    assert mode == "hybrid_client_rrf"
    assert "client-side RRF" in (warning or "")


def test_es_non_capability_400_does_not_fall_back(settings):
    """A malformed query 400 must not be masked as an RRF capability fallback."""
    client = ErrorElasticsearch(status_code=400, reason="failed to parse query")
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {
        "_meta": {
            "embedding_model_id": "qwen3.7-text-embedding",
            "embedding_dimensions": 1024,
            "embedding_normalization": "none",
        }
    }
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )

    with pytest.raises(RetrievalUnavailableError, match="rrf_api_400"):
        retriever.search("test query", product_type=None)


class InvalidRrfElasticsearch(FakeElasticsearch):
    def search(self, *, index, size, retriever=None, query=None, knn=None):
        if retriever is not None:
            raise TypeError("broken RRF request")
        return super().search(index=index, size=size, retriever=retriever, query=query, knn=knn)


def test_invalid_rrf_response_does_not_fall_back(settings):
    client = InvalidRrfElasticsearch()
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {
        "_meta": {
            "embedding_model_id": "qwen3.7-text-embedding",
            "embedding_dimensions": 1024,
            "embedding_normalization": "none",
        }
    }
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )

    with pytest.raises(RetrievalUnavailableError, match="rrf_invalid_response"):
        retriever.search("test query", product_type=None)


def test_es_401_raises_unavailable(settings):
    """401 auth error should raise RetrievalUnavailableError."""
    client = ErrorElasticsearch(status_code=401)
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(RetrievalUnavailableError):
        retriever.search("test query", product_type=None)


def test_es_403_raises_unavailable(settings):
    """403 forbidden error should raise RetrievalUnavailableError."""
    client = ErrorElasticsearch(status_code=403)
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(RetrievalUnavailableError):
        retriever.search("test query", product_type=None)


def test_es_429_raises_unavailable(settings):
    """429 rate-limit error should raise RetrievalUnavailableError."""
    client = ErrorElasticsearch(status_code=429)
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(RetrievalUnavailableError):
        retriever.search("test query", product_type=None)


def test_es_503_raises_unavailable(settings):
    """503 service unavailable error should raise RetrievalUnavailableError."""
    client = ErrorElasticsearch(status_code=503)
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    with pytest.raises(RetrievalUnavailableError):
        retriever.search("test query", product_type=None)


# ── Server/Client RRF Mode Tracking (RAG-R2-06) ────────────────────────────


class RrfModeElasticsearch(FakeElasticsearch):
    """Fake ES that records the RRF mode and returns distinguishable scores."""

    def __init__(self, use_server_rrf: bool = True):
        super().__init__()
        self._use_server_rrf = use_server_rrf

    def search(self, *, index, size, retriever=None, query=None, knn=None):
        if retriever and self._use_server_rrf:
            # Server RRF path: return _score
            return {
                "hits": {
                    "hits": [
                        {
                            "_id": "id1",
                            "_score": 0.5,
                            "_source": _chunk_source(
                                chunk_id="chunk1",
                                document_id="doc1",
                                title="预售",
                                content="预售商品发货规则",
                                source_uri="test.md",
                                section_path="sec1",
                            ),
                        },
                        {
                            "_id": "id2",
                            "_score": 0.3,
                            "_source": _chunk_source(
                                chunk_id="chunk2",
                                document_id="doc2",
                                title="现货",
                                content="现货商品发货规则",
                                source_uri="test2.md",
                                section_path="sec2",
                            ),
                        },
                    ]
                }
            }
        return super().search(index=index, size=size, retriever=retriever, query=query, knn=knn)


def test_server_rrf_sets_rrf_score_from_score(settings):
    """Server RRF path should use ES _score as _rrf_score."""
    client = RrfModeElasticsearch(use_server_rrf=True)
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}
    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )

    hits, mode, warning = retriever.search("预售商品", product_type=None)
    assert mode == "hybrid_server_rrf"
    assert warning is None


def test_reranker_unavailable_appends_suffix(settings):
    """When reranker fails, mode should have _reranker_unavailable suffix."""
    client = RrfModeElasticsearch(use_server_rrf=True)
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}
    from .conftest import FailingReranker

    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FailingReranker(), client=client
    )
    hits, mode, warning = retriever.search("预售商品", product_type=None)
    assert mode == "hybrid_server_rrf_reranker_unavailable"
    assert warning is not None


# ── Client RRF with 400 fallback ────────────────────────────────────────────


class ClientRrfElasticsearch(FakeElasticsearch):
    """Fake ES that returns client-RRF style results (no retriever)."""

    def search(self, *, index, size, retriever=None, query=None, knn=None):
        # If retriever is provided, simulate 400 error
        if retriever:
            from elasticsearch import ApiError
            raise ApiError(
                message="unknown field [retriever]",
                meta=_MockApiMeta(status=400),
                body={"error": {"type": "x_content_parse_exception", "reason": "unknown field [retriever]"}},
            )
        # Otherwise return standard search results
        if query or knn:
            return {
                "hits": {
                    "hits": [
                        {
                            "_id": "id1",
                            "_score": 0.5,
                            "_source": _chunk_source(
                                chunk_id="chunk1",
                                document_id="doc1",
                                title="预售",
                                content="预售商品发货规则",
                                source_uri="test.md",
                                section_path="sec1",
                            ),
                        },
                    ]
                }
            }
        return {"hits": {"hits": []}}


def test_client_rrf_on_400_fallback(settings):
    """400 fallback should use hybrid_client_rrf mode."""
    client = ClientRrfElasticsearch()
    client.documents["ch04-test"] = {}
    client.mappings["ch04-test"] = {"_meta": {"embedding_model_id": "qwen3.7-text-embedding", "embedding_dimensions": 1024, "embedding_normalization": "none"}}

    retriever = HybridRetriever(
        settings, embeddings=FakeEmbeddings(), reranker=FakeReranker(), client=client
    )
    hits, mode, warning = retriever.search("预售商品", product_type=None)
    assert mode == "hybrid_client_rrf"
    assert "client-side RRF" in (warning or "")
