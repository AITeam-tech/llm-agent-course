from __future__ import annotations

from collections import Counter
from dataclasses import replace
from math import sqrt
from typing import Any, Sequence

import pytest

from ch04_rag.config import Settings
from ch04_rag.embeddings import ModelUnavailableError


class FakeEmbeddings:
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        keys = ("预售", "现货", "定制", "发货", "尾款", "48", "10")
        values = [float(text.count(key)) for key in keys]
        norm = sqrt(sum(value * value for value in values)) or 1.0
        return [value / norm for value in values]


class FakeReranker:
    def rerank(self, query: str, passages: Sequence[str]) -> list[float]:
        return [10.0 if "预售" in passage else 1.0 for passage in passages]


class FailingReranker:
    def rerank(self, query: str, passages: Sequence[str]) -> list[float]:
        raise ModelUnavailableError("test reranker unavailable")


class FakeIndices:
    def __init__(self, parent: "FakeElasticsearch"):
        self.parent = parent

    def exists(self, *, index: str) -> bool:
        return index in self.parent.documents

    def create(self, *, index: str, mappings: dict[str, Any]) -> None:
        self.parent.documents.setdefault(index, {})

    def delete(self, *, index: str) -> None:
        self.parent.documents.pop(index, None)


class FakeElasticsearch:
    def __init__(self):
        self.documents: dict[str, dict[str, dict[str, Any]]] = {}
        self.indices = FakeIndices(self)

    def info(self) -> dict[str, str]:
        return {"cluster_name": "fake"}

    def bulk(self, *, operations: list[dict[str, Any]], refresh: bool) -> dict[str, bool]:
        for index in range(0, len(operations), 2):
            action = operations[index]["index"]
            document = operations[index + 1]
            self.documents.setdefault(action["_index"], {})[action["_id"]] = document
        return {"errors": False}

    def search(self, *, index: str, size: int, retriever=None, query=None, knn=None):
        docs = list(self.documents.get(index, {}).items())
        if retriever:
            retrievers = retriever["rrf"]["retrievers"]
            standard = retrievers[0]["retriever"]["standard"]["query"]
            knn_query = retrievers[1]["retriever"]["knn"]
            lexical = self._standard(docs, standard)
            vector = self._vector(docs, knn_query)
            merged: dict[str, tuple[float, dict[str, Any]]] = {}
            for hits in (lexical, vector):
                for rank, hit in enumerate(hits, start=1):
                    score, source = merged.get(hit["_id"], (0.0, hit["_source"]))
                    merged[hit["_id"]] = (score + 1 / (60 + rank), source)
            ranked = sorted(merged.items(), key=lambda item: item[1][0], reverse=True)
            return {"hits": {"hits": [{"_id": key, "_score": value[0], "_source": value[1]} for key, value in ranked[:size]]}}
        if query:
            hits = self._standard(docs, query)
        elif knn:
            hits = self._vector(docs, knn)
        else:
            hits = []
        return {"hits": {"hits": hits[:size]}}

    def _standard(self, docs, query):
        body = query.get("bool", {})
        multi_match = body.get("must", [{}])[0].get("multi_match", {})
        text = multi_match.get("query", "")
        filters = body.get("filter", [])
        terms = [term for term in ("预售", "现货", "定制", "发货", "尾款", "48", "10") if term in text]
        hits = []
        for key, source in docs:
            if not self._matches_filters(source, filters):
                continue
            haystack = " ".join(str(value) for value in source.values())
            score = float(sum(term in haystack for term in terms))
            if score:
                hits.append({"_id": key, "_score": score, "_source": source})
        return sorted(hits, key=lambda item: item["_score"], reverse=True)

    def _vector(self, docs, knn):
        query_vector = knn["query_vector"]
        filters = knn.get("filter", [])
        hits = []
        for key, source in docs:
            if not self._matches_filters(source, filters):
                continue
            vector = source["content_vector"]
            score = sum(left * right for left, right in zip(query_vector, vector, strict=True))
            hits.append({"_id": key, "_score": score, "_source": source})
        return sorted(hits, key=lambda item: item["_score"], reverse=True)

    @staticmethod
    def _matches_filters(source, filters) -> bool:
        for clause in filters:
            key, value = next(iter(clause.get("term", {}).items()))
            if source.get(key) != value:
                return False
        return True


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        elasticsearch_url="http://fake-es:9200",
        elasticsearch_index="ch04-test",
        embedding_model_id="BAAI/bge-m3",
        reranker_model_id="BAAI/bge-reranker-base",
        model_cache_dir=tmp_path / "models",
        device="cpu",
        hf_endpoint="https://hf-mirror.com",
        llm_api_key="test-key",
        llm_base_url="https://example.test/v1",
        llm_model_id="test-model",
        llm_remote_enabled=True,
        elasticsearch_username="elastic",
        elasticsearch_password="test-password",
    )
