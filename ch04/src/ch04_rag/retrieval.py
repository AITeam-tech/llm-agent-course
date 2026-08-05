from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Sequence

from elasticsearch import ApiError, Elasticsearch

from .config import Settings
from .embeddings import EmbeddingModel, ModelUnavailableError, Reranker, SentenceTransformerModels
from .ingest import chunk_document
from .models import KnowledgeDocument, SearchHit


class RetrievalUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class IndexResult:
    indexed_documents: int
    indexed_chunks: int
    index_name: str


class HybridRetriever:
    """Elasticsearch BM25 + dense vector KNN + weighted RRF retrieval."""

    def __init__(
        self,
        settings: Settings,
        *,
        embeddings: EmbeddingModel | None = None,
        reranker: Reranker | None = None,
        client: Elasticsearch | Any | None = None,
    ):
        self.settings = settings
        self.embeddings = embeddings or SentenceTransformerModels(settings)
        self.reranker = reranker or SentenceTransformerModels(settings)
        client_options: dict[str, Any] = {
            "request_timeout": settings.elasticsearch_request_timeout,
            "max_retries": settings.elasticsearch_max_retries,
            "retry_on_timeout": True,
            "basic_auth": (
                settings.elasticsearch_username,
                settings.elasticsearch_password,
            ),
        }
        self.client = client or Elasticsearch(settings.elasticsearch_url, **client_options)

    def health(self) -> None:
        try:
            self.client.info()
        except Exception as exc:
            raise RetrievalUnavailableError("Elasticsearch is unavailable") from exc

    def reindex(self, documents: Sequence[KnowledgeDocument], *, full_rebuild: bool) -> IndexResult:
        try:
            self.health()
            if full_rebuild and self.client.indices.exists(index=self.settings.elasticsearch_index):
                self.client.indices.delete(index=self.settings.elasticsearch_index)
            self._ensure_index()
            chunks = [
                chunk
                for document in documents
                for chunk in chunk_document(document)
            ]
            vectors = self.embeddings.embed_documents([chunk.content for chunk in chunks])
            if len(vectors) != len(chunks):
                raise RetrievalUnavailableError("Embedding result count does not match chunk count")
            operations: list[dict[str, Any]] = []
            for chunk, vector in zip(chunks, vectors, strict=True):
                operations.extend(
                    [
                        {"index": {"_index": self.settings.elasticsearch_index, "_id": chunk.chunk_id}},
                        {
                            "chunk_id": chunk.chunk_id,
                            "document_id": chunk.document_id,
                            "chunk_no": chunk.chunk_no,
                            "title": chunk.title,
                            "content": chunk.content,
                            "content_vector": vector,
                            "source_uri": chunk.source_uri,
                            "section_path": chunk.section_path,
                            "product_type": chunk.product_type,
                            "tags": chunk.tags,
                        },
                    ]
                )
            if operations:
                response = self.client.bulk(operations=operations, refresh=True)
                if response.get("errors"):
                    raise RetrievalUnavailableError("Elasticsearch rejected one or more chunks")
            return IndexResult(
                indexed_documents=len(documents),
                indexed_chunks=len(chunks),
                index_name=self.settings.elasticsearch_index,
            )
        except ModelUnavailableError:
            raise
        except RetrievalUnavailableError:
            raise
        except Exception as exc:
            raise RetrievalUnavailableError("Knowledge indexing failed") from exc

    def search(
        self,
        queries: Sequence[str],
        *,
        product_type: str | None,
        limit: int | None = None,
    ) -> tuple[list[SearchHit], str, str | None]:
        try:
            self.health()
            per_query: list[list[dict[str, Any]]] = []
            for query in queries:
                per_query.append(self._hybrid_for_one_query(query, product_type))
            fused = self._fuse_ranked_lists(per_query, weight=1.0)
            mode, warning = "hybrid_rrf_reranked", None
            try:
                fused = self._rerank(queries[0], fused)
            except ModelUnavailableError as exc:
                mode, warning = "hybrid_rrf_reranker_unavailable", str(exc)
            return self._to_hits(fused, mode, limit or self.settings.final_limit), mode, warning
        except ModelUnavailableError:
            raise
        except RetrievalUnavailableError:
            raise
        except Exception as exc:
            raise RetrievalUnavailableError("Knowledge search failed") from exc

    def _ensure_index(self) -> None:
        if self.client.indices.exists(index=self.settings.elasticsearch_index):
            return
        self.client.indices.create(
            index=self.settings.elasticsearch_index,
            mappings={
                "properties": {
                    "chunk_id": {"type": "keyword"},
                    "document_id": {"type": "keyword"},
                    "chunk_no": {"type": "integer"},
                    "title": {"type": "text"},
                    "content": {"type": "text"},
                    "source_uri": {"type": "keyword"},
                    "section_path": {"type": "text"},
                    "product_type": {"type": "keyword"},
                    "tags": {"type": "keyword"},
                    "content_vector": {
                        "type": "dense_vector",
                        "dims": 1024,
                        "index": True,
                        "similarity": "cosine",
                    },
                }
            },
        )

    def _hybrid_for_one_query(
        self, query: str, product_type: str | None
    ) -> list[dict[str, Any]]:
        vector = self.embeddings.embed_query(query)
        filters = [{"term": {"product_type": product_type}}] if product_type else []
        lexical_query = {
            "multi_match": {
                "query": query,
                "fields": ["title^4", "section_path^2", "content", "tags^2"],
                "operator": "or",
            }
        }
        standard_query: dict[str, Any] = {"bool": {"must": [lexical_query]}}
        if filters:
            standard_query["bool"]["filter"] = filters
        knn: dict[str, Any] = {
            "field": "content_vector",
            "query_vector": vector,
            "k": self.settings.candidate_limit,
            "num_candidates": max(self.settings.candidate_limit * 4, 80),
        }
        if filters:
            knn["filter"] = filters
        try:
            response = self.client.search(
                index=self.settings.elasticsearch_index,
                size=self.settings.candidate_limit,
                retriever={
                    "rrf": {
                        "retrievers": [
                            {"retriever": {"standard": {"query": standard_query}}, "weight": 1.0},
                            {"retriever": {"knn": knn}, "weight": 1.0},
                        ],
                        "rank_window_size": self.settings.candidate_limit,
                        "rank_constant": self.settings.rrf_rank_constant,
                    }
                },
            )
            return self._ranked_hits(response["hits"]["hits"])
        except (ApiError, TypeError, ValueError):
            return self._client_side_rrf(standard_query, knn)

    def _client_side_rrf(
        self, standard_query: dict[str, Any], knn: dict[str, Any]
    ) -> list[dict[str, Any]]:
        lexical = self.client.search(
            index=self.settings.elasticsearch_index,
            size=self.settings.candidate_limit,
            query=standard_query,
        )["hits"]["hits"]
        vector = self.client.search(
            index=self.settings.elasticsearch_index,
            size=self.settings.candidate_limit,
            knn=knn,
        )["hits"]["hits"]
        return self._fuse_ranked_lists([self._ranked_hits(lexical), self._ranked_hits(vector)])

    def _fuse_ranked_lists(
        self, ranked_lists: Sequence[Sequence[dict[str, Any]]], *, weight: float = 1.0
    ) -> list[dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        for hits in ranked_lists:
            for rank, hit in enumerate(hits, start=1):
                chunk_id = str(hit["_source"]["chunk_id"])
                current = merged.setdefault(chunk_id, {**hit, "_rrf_score": 0.0})
                current["_rrf_score"] += weight / (self.settings.rrf_rank_constant + rank)
        return sorted(merged.values(), key=lambda item: item["_rrf_score"], reverse=True)

    def _ranked_hits(self, hits: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**hit, "_rrf_score": 1.0 / (self.settings.rrf_rank_constant + rank)} for rank, hit in enumerate(hits, start=1)]

    def _rerank(self, query: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
        candidates = hits[: self.settings.candidate_limit]
        scores = self.reranker.rerank(query, [hit["_source"]["content"] for hit in candidates])
        if len(scores) != len(candidates):
            raise ModelUnavailableError("Reranker result count does not match candidates")
        minimum, maximum = min(scores, default=0.0), max(scores, default=0.0)
        max_rrf = max((float(hit["_rrf_score"]) for hit in candidates), default=1.0)
        for hit, score in zip(candidates, scores, strict=True):
            semantic = (score - minimum) / (maximum - minimum) if maximum > minimum else 1.0
            rank_signal = float(hit["_rrf_score"]) / max_rrf if max_rrf else 0.0
            hit["_rerank_score"] = score
            hit["_final_score"] = 0.8 * semantic + 0.2 * rank_signal
        return sorted(candidates, key=lambda item: item["_final_score"], reverse=True)

    def _to_hits(self, items: Sequence[dict[str, Any]], mode: str, limit: int) -> list[SearchHit]:
        results: list[SearchHit] = []
        seen_documents: set[str] = set()
        for item in items:
            source = item["_source"]
            if source["document_id"] in seen_documents:
                continue
            seen_documents.add(source["document_id"])
            results.append(
                SearchHit(
                    chunk_id=source["chunk_id"],
                    title=source["title"],
                    content=source["content"],
                    source_uri=source["source_uri"],
                    section_path=source.get("section_path", ""),
                    product_type=source.get("product_type"),
                    score=float(item.get("_final_score", item.get("_score", 0.0))),
                    rrf_score=float(item.get("_rrf_score", 0.0)),
                    rerank_score=(
                        float(item["_rerank_score"]) if item.get("_rerank_score") is not None else None
                    ),
                    retrieval_mode=mode,
                )
            )
            if len(results) >= limit:
                break
        return results
