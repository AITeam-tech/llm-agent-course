from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Sequence

from elasticsearch import ApiError, Elasticsearch

from .config import Settings
from .embeddings import BailianModels, EmbeddingModel, ModelUnavailableError, Reranker
from .ingest import chunk_document
from .models import ChunkFragment, KnowledgeDocument, SearchHit


class RetrievalUnavailableError(RuntimeError):
    pass


class ModelVersionMismatchError(RuntimeError):
    pass


def _api_status(exc: ApiError) -> int:
    """Return the Elasticsearch status code across client-library versions."""
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "meta", None), "status", None)
    return int(status or 0)


def _is_rrf_unsupported_error(exc: ApiError) -> bool:
    """Whether ES explicitly rejected the RRF retriever as unsupported.

    A generic 400 can be caused by a malformed query, mapping problem, or a
    proxy error.  Those must surface instead of silently changing retrieval
    behavior.  ES version incompatibility is identified by an unsupported /
    unknown RRF retriever or field in the structured error diagnostics.
    """
    if _api_status(exc) != 400:
        return False

    details = [str(exc)]
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            details.extend(
                str(error.get(key, ""))
                for key in ("type", "reason", "caused_by", "root_cause")
            )
    diagnostic = " ".join(details).lower()
    identifies_rrf = "rrf" in diagnostic or "retriever" in diagnostic
    unsupported_markers = (
        "unsupported",
        "not supported",
        "does not support",
        "unknown field",
        "unknown retriever",
        "unrecognized",
    )
    return identifies_rrf and any(marker in diagnostic for marker in unsupported_markers)


@dataclass(frozen=True)
class IndexResult:
    indexed_documents: int
    indexed_chunks: int
    index_name: str


class HybridRetriever:
    """Elasticsearch BM25 + dense vector KNN + weighted RRF retrieval."""

    # Keep complementary evidence from one policy while preventing a single
    # document from filling the entire candidate list with near-duplicates.
    _MAX_CHUNKS_PER_DOCUMENT = 2

    def __init__(
        self,
        settings: Settings,
        *,
        embeddings: EmbeddingModel | None = None,
        reranker: Reranker | None = None,
        client: Elasticsearch | Any | None = None,
    ):
        self.settings = settings
        bailian_models = BailianModels(settings)
        self.embeddings = embeddings or bailian_models
        self.reranker = reranker or bailian_models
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
            vectors = self.embeddings.embed_documents(
                [chunk.embedding_text or chunk.content for chunk in chunks]
            )
            if len(vectors) != len(chunks):
                raise RetrievalUnavailableError("Embedding result count does not match chunk count")
            operations: list[dict[str, Any]] = []
            for chunk, vector in zip(chunks, vectors, strict=True):
                section_paths = list(
                    dict.fromkeys(
                        fragment.section_path
                        for fragment in chunk.fragments
                        if fragment.section_path
                    )
                )
                operations.extend(
                    [
                        {"index": {"_index": self.settings.elasticsearch_index, "_id": chunk.chunk_id}},
                        {
                            "chunk_id": chunk.chunk_id,
                            "document_id": chunk.document_id,
                            "chunk_no": chunk.chunk_no,
                            "title": chunk.title,
                            "content": chunk.content,
                            "embedding_text": chunk.embedding_text or chunk.content,
                            "content_vector": vector,
                            "source_uri": chunk.source_uri,
                            "source_version": chunk.source_version,
                            "section_paths": section_paths,
                            "fragments": [
                                {
                                    "section_path": fragment.section_path,
                                    "content_span": {
                                        "start": fragment.content_span[0],
                                        "end": fragment.content_span[1],
                                    },
                                    "source_span": {
                                        "start": fragment.source_span[0],
                                        "end": fragment.source_span[1],
                                    },
                                }
                                for fragment in chunk.fragments
                            ],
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
        except ModelVersionMismatchError:
            raise  # 保留稳定错误类型，应用层应将其作为配置/迁移错误处理
        except ModelUnavailableError:
            raise
        except RetrievalUnavailableError:
            raise
        except Exception as exc:
            raise RetrievalUnavailableError("Knowledge indexing failed") from exc

    def search(
        self,
        query: str,
        *,
        product_type: str | None,
        limit: int | None = None,
    ) -> tuple[list[SearchHit], str, str | None]:
        try:
            self.health()
            fused, rrf_mode, rrf_warning = self._hybrid_for_one_query(query, product_type)
            mode, warning = rrf_mode, rrf_warning
            try:
                fused = self._rerank(query, fused, mode)
            except ModelUnavailableError as exc:
                mode, warning = f"{rrf_mode}_reranker_unavailable", str(exc)
            return self._to_hits(fused, mode, limit or self.settings.final_limit), mode, warning
        except ModelUnavailableError:
            raise
        except RetrievalUnavailableError:
            raise
        except Exception as exc:
            raise RetrievalUnavailableError("Knowledge search failed") from exc

    def _ensure_index(self) -> None:
        if self.client.indices.exists(index=self.settings.elasticsearch_index):
            self._validate_model_identity()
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
                    "embedding_text": {"type": "text", "index": False},
                    "source_uri": {"type": "keyword"},
                    "section_paths": {"type": "text"},
                    "source_version": {"type": "keyword"},
                    "fragments": {"type": "object", "enabled": False},
                    "product_type": {"type": "keyword"},
                    "tags": {"type": "keyword"},
                    "content_vector": {
                        "type": "dense_vector",
                        "dims": self.settings.embedding_dimensions,
                        "index": True,
                        "similarity": "cosine",
                    },
                },
                "_meta": {
                    "embedding_model_id": self.settings.embedding_model_id,
                    "embedding_dimensions": self.settings.embedding_dimensions,
                    "embedding_normalization": self.settings.embedding_normalization,
                },
            },
        )

    def _validate_model_identity(self) -> None:
        """校验索引使用的模型与当前配置一致，防止不同向量空间混写。"""
        index_name = self.settings.elasticsearch_index
        current_model = self.settings.embedding_model_id
        current_dims = self.settings.embedding_dimensions
        current_norm = self.settings.embedding_normalization
        response = self.client.indices.get(index=index_name)
        index_meta = response.get(index_name, {}).get("mappings", {}).get("_meta", {}) or {}
        required_fields = (
            "embedding_model_id",
            "embedding_dimensions",
            "embedding_normalization",
        )
        missing_fields = [
            field
            for field in required_fields
            if index_meta.get(field) is None or index_meta.get(field) == ""
        ]
        # Any missing identity component makes the vector space unverifiable.
        if missing_fields:
            raise ModelVersionMismatchError(
                f"Index '{index_name}' is missing embedding metadata: "
                f"{', '.join(missing_fields)}. "
                f"Rebuild with --full-rebuild to record model identity."
            )
        stored_model = index_meta["embedding_model_id"]
        stored_dims = index_meta["embedding_dimensions"]
        stored_norm = index_meta["embedding_normalization"]
        if stored_model != current_model:
            raise ModelVersionMismatchError(
                f"Index was built with model '{stored_model}', "
                f"current is '{current_model}'. "
                f"Rebuild the index with --full-rebuild to migrate."
            )
        if stored_dims != current_dims:
            raise ModelVersionMismatchError(
                f"Index dimension is {stored_dims}, "
                f"current is {current_dims}. "
                f"Rebuild the index with --full-rebuild to migrate."
            )
        if stored_norm != current_norm:
            raise ModelVersionMismatchError(
                f"Index normalization is '{stored_norm}', "
                f"current is '{current_norm}'. "
                f"Rebuild the index with --full-rebuild to migrate."
            )
        mappings = response.get(index_name, {}).get("mappings", {}) or {}
        properties = mappings.get("properties", {}) or {}
        required_provenance = {
            "source_version": {"type": "keyword"},
            "section_paths": {"type": "text"},
            "fragments": {"type": "object", "enabled": False},
        }
        missing_provenance = [field for field in required_provenance if field not in properties]
        invalid_provenance = [
            field
            for field, expected in required_provenance.items()
            if field in properties and properties[field].get("type") != expected["type"]
        ]
        invalid_fragments = properties.get("fragments") != required_provenance["fragments"]
        if missing_provenance or invalid_provenance or invalid_fragments:
            details = ", ".join(missing_provenance or invalid_provenance) or "fragments mapping"
            raise ModelVersionMismatchError(
                f"Index '{index_name}' is missing the chunk provenance schema ({details}). "
                f"Rebuild with --full-rebuild to migrate."
            )

    def _hybrid_for_one_query(
        self, query: str, product_type: str | None
    ) -> tuple[list[dict[str, Any]], str, str | None]:
        vector = self.embeddings.embed_query(query)
        filters = [{"term": {"product_type": product_type}}] if product_type else []
        lexical_query = {
            "multi_match": {
                "query": query,
                "fields": ["title^4", "section_paths^2", "content", "tags^2"],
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
            # ES 8.17 使用等权 RRF 请求（不带 weight 参数）
            response = self.client.search(
                index=self.settings.elasticsearch_index,
                size=self.settings.candidate_limit,
                retriever={
                    "rrf": {
                        "retrievers": [
                            {"standard": {"query": standard_query}},
                            {"knn": knn},
                        ],
                        "rank_window_size": self.settings.candidate_limit,
                        "rank_constant": self.settings.rrf_rank_constant,
                    }
                },
            )
            # 服务端 RRF：使用 ES 返回的 _score 作为排名信号
            hits = list(response["hits"]["hits"])
            for hit in hits:
                hit["_rrf_score"] = float(hit.get("_score", 0.0))
            return hits, "hybrid_server_rrf", None
        except ApiError as exc:
            status = _api_status(exc)
            # Only an explicit unsupported-RRF diagnostic may use fallback.
            if _is_rrf_unsupported_error(exc):
                hits, mode, warning = self._client_side_rrf(standard_query, knn)
                return hits, mode, warning
            raise RetrievalUnavailableError(
                f"Elasticsearch RRF request failed [rrf_api_{status or 'unknown'}]"
            ) from exc
        except (TypeError, ValueError) as exc:
            raise RetrievalUnavailableError(
                "Elasticsearch RRF request or response is invalid [rrf_invalid_response]"
            ) from exc

    def _client_side_rrf(
        self, standard_query: dict[str, Any], knn: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], str, str | None]:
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
        hits = self._fuse_ranked_lists([
            self._ranked_hits(lexical),
            self._ranked_hits(vector),
        ])
        return hits, "hybrid_client_rrf", "ES RRF retriever unavailable, used client-side RRF"

    def _fuse_ranked_lists(
        self,
        ranked_lists: Sequence[Sequence[dict[str, Any]]],
        *,
        weights: Sequence[float] | None = None,
    ) -> list[dict[str, Any]]:
        if weights is None:
            weights = [1.0] * len(ranked_lists)
        if len(weights) != len(ranked_lists):
            raise ValueError(
                f"Number of weights ({len(weights)}) must match "
                f"number of ranked lists ({len(ranked_lists)})"
            )
        merged: dict[str, dict[str, Any]] = {}
        for w, hits in zip(weights, ranked_lists, strict=True):
            for rank, hit in enumerate(hits, start=1):
                chunk_id = str(hit["_source"]["chunk_id"])
                current = merged.setdefault(chunk_id, {**hit, "_rrf_score": 0.0})
                current["_rrf_score"] += w / (self.settings.rrf_rank_constant + rank)
        return sorted(merged.values(), key=lambda item: item["_rrf_score"], reverse=True)

    def _ranked_hits(self, hits: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """为单路召回的每篇文档附加基于排名的 _rrf_score。

        仅在客户端降级路径中使用，用于 _fuse_ranked_lists() 融合。
        服务端 RRF 路径直接使用 ES 返回的 _score。
        """
        return [
            {**hit, "_rrf_score": 1.0 / (self.settings.rrf_rank_constant + rank)}
            for rank, hit in enumerate(hits, start=1)
        ]

    def _rerank(self, query: str, hits: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
        candidates = hits[: self.settings.candidate_limit]
        scores = self.reranker.rerank(query, [hit["_source"]["content"] for hit in candidates])
        if len(scores) != len(candidates):
            raise ModelUnavailableError("Reranker result count does not match candidates")
        minimum, maximum = min(scores, default=0.0), max(scores, default=0.0)
        # 根据模式选择排名信号：服务端使用 _score，客户端使用 _rrf_score
        is_server = "server" in mode
        rank_key = "_score" if is_server else "_rrf_score"
        max_rank = max((float(hit.get(rank_key, 0.0)) for hit in candidates), default=1.0)
        for hit, score in zip(candidates, scores, strict=True):
            semantic = (score - minimum) / (maximum - minimum) if maximum > minimum else 1.0
            rank_signal = float(hit.get(rank_key, 0.0)) / max_rank if max_rank else 0.0
            hit["_rerank_score"] = score
            hit["_final_score"] = 0.8 * semantic + 0.2 * rank_signal
        return sorted(candidates, key=lambda item: item["_final_score"], reverse=True)

    def _fetch_neighbors(
        self, document_id: str, chunk_no: int, *, window: int
    ) -> list[dict[str, Any]]:
        """按 document_id + chunk_no 范围取兄弟 chunk，用于上下文扩展。

        复用已有索引字段（document_id 为 keyword、chunk_no 为 integer），
        不需要额外维护父层索引。失败时返回空列表，调用方回退到 content。
        """
        if window <= 0:
            return []
        try:
            response = self.client.search(
                index=self.settings.elasticsearch_index,
                size=window * 2 + 1,
                query={
                    "bool": {
                        "must": [
                            {"term": {"document_id": document_id}},
                            {"range": {
                                "chunk_no": {
                                    "gte": chunk_no - window,
                                    "lte": chunk_no + window,
                                }
                            }},
                        ]
                    }
                },
            )
            return list(response["hits"]["hits"])
        except Exception:
            return []

    def _to_hits(self, items: Sequence[dict[str, Any]], mode: str, limit: int) -> list[SearchHit]:
        results: list[SearchHit] = []
        seen_chunks: set[str] = set()
        document_counts: defaultdict[str, int] = defaultdict(int)
        for item in items:
            source = item["_source"]
            chunk_id = source["chunk_id"]
            document_id = source["document_id"]
            if chunk_id in seen_chunks or document_counts[document_id] >= self._MAX_CHUNKS_PER_DOCUMENT:
                continue
            seen_chunks.add(chunk_id)
            document_counts[document_id] += 1
            fragments = [
                ChunkFragment(
                    section_path=str(fragment.get("section_path", "")),
                    content_span=(
                        int(fragment.get("content_span", {}).get("start", 0)),
                        int(fragment.get("content_span", {}).get("end", 0)),
                    ),
                    source_span=(
                        int(fragment.get("source_span", {}).get("start", 0)),
                        int(fragment.get("source_span", {}).get("end", 0)),
                    ),
                )
                for fragment in source.get("fragments", [])
                if isinstance(fragment, dict)
            ]
            # 上下文扩展：命中 chunk 后按 document_id + chunk_no 范围拉前后兄弟，
            # 拼成 expanded_context 交给生成层；content 仍保留原 chunk 用于精确溯源。
            chunk_no = source.get("chunk_no")
            expanded_text = source["content"]
            if isinstance(chunk_no, int):
                neighbors = self._fetch_neighbors(
                    document_id, chunk_no, window=self.settings.context_window
                )
                if neighbors:
                    ordered = sorted(
                        neighbors,
                        key=lambda hit: hit["_source"].get("chunk_no", chunk_no),
                    )
                    expanded_text = "\n\n".join(
                        hit["_source"]["content"] for hit in ordered
                    )
            results.append(
                SearchHit(
                    chunk_id=source["chunk_id"],
                    title=source["title"],
                    content=source["content"],
                    source_uri=source["source_uri"],
                    source_version=source.get("source_version", ""),
                    product_type=source.get("product_type"),
                    score=float(item.get("_final_score", item.get("_score", 0.0))),
                    rrf_score=float(item.get("_rrf_score", 0.0)),
                    rerank_score=(
                        float(item["_rerank_score"]) if item.get("_rerank_score") is not None else None
                    ),
                    retrieval_mode=mode,
                    fragments=fragments,
                    expanded_context=expanded_text,
                )
            )
            if len(results) >= limit:
                break
        return results
