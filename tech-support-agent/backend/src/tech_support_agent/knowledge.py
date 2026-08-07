from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from elasticsearch import ApiError, Elasticsearch

from .config import Settings
from .knowledge_ingest import chunk_document
from .rag_models import LocalRagModels, RagModelUnavailableError
from .repository import Repository
from .seeds import seed_knowledge_documents


class RagModels(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...

    def rerank(self, query: str, passages: list[str]) -> list[float]: ...


@dataclass
class ReindexResult:
    indexed_documents: int
    indexed_chunks: int
    backend_used: str
    index_name: str


class KnowledgeService:
    _BULK_CHUNK_BATCH_SIZE = 200

    def __init__(
        self,
        settings: Settings,
        repository: Repository,
        *,
        models: RagModels | None = None,
    ):
        self.settings = settings
        self.repository = repository
        self.models = models or LocalRagModels(settings.rag)
        self._client: Elasticsearch | None = None
        self._last_error: str | None = None
        self._seed_documents_synced = False
        if settings.elasticsearch_url:
            client_kwargs: dict[str, Any] = {
                "request_timeout": 15,
                "verify_certs": settings.elasticsearch_verify_certs,
            }
            if settings.elasticsearch_username and settings.elasticsearch_password:
                client_kwargs["basic_auth"] = (
                    settings.elasticsearch_username,
                    settings.elasticsearch_password,
                )
            if settings.elasticsearch_ca_certs:
                client_kwargs["ca_certs"] = settings.elasticsearch_ca_certs
            self._client = Elasticsearch(settings.elasticsearch_url, **client_kwargs)

    @property
    def backend_name(self) -> str:
        return "hybrid_elasticsearch"

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def mark_unavailable(self, exc: Exception) -> None:
        self._last_error = str(exc)

    def mark_available(self) -> None:
        self._last_error = None

    def ensure_ready(self) -> None:
        client = self._require_client()
        client.info()
        self._ensure_aliases()
        self.mark_available()

    def bootstrap_indices(self) -> None:
        try:
            self.ensure_ready()
            # Seed documents are only a first-run fallback.  A new service
            # instance must not append them to an offline-built knowledge base,
            # otherwise they silently pollute production retrieval results.
            if not self._has_indexed_documents():
                self._sync_knowledge_documents(seed_knowledge_documents())
            self._seed_documents_synced = True
            self.mark_available()
        except Exception as exc:
            self.mark_unavailable(exc)
            raise

    def search(
        self,
        query: str,
        top_k: int = 3,
        *,
        project_key: str | None = None,
    ) -> list[dict[str, Any]]:
        try:
            if not self._seed_documents_synced:
                self.bootstrap_indices()
            top_k = min(max(top_k, 1), self.settings.rag.retrieval_max_result_limit)
            try:
                hits = self._hybrid_search(query, project_key=project_key)
                retrieval_mode = "hybrid"
            except RagModelUnavailableError as exc:
                hits = self._lexical_search(query, project_key=project_key)
                retrieval_mode = "lexical_degraded"
                model_warning = str(exc)
            else:
                model_warning = None
            if self.settings.rag.reranker_enabled and retrieval_mode == "hybrid":
                try:
                    hits = self._rerank(query, hits)
                    retrieval_mode = "hybrid_reranked"
                except RagModelUnavailableError as exc:
                    # Dense retrieval has already succeeded.  Keep those
                    # candidates available while the optional local reranker
                    # is being downloaded or repaired.
                    retrieval_mode = "hybrid_reranker_unavailable"
                    model_warning = str(exc)
            self.mark_available()
        except Exception as exc:
            self.mark_unavailable(exc)
            return []

        items: list[dict[str, Any]] = []
        chunks_per_document: dict[str, int] = {}
        for hit in hits:
            source = hit["_source"]
            source_uri = str(source.get("source_uri", source["document_id"]))
            if (
                chunks_per_document.get(source_uri, 0)
                >= self.settings.rag.retrieval_max_chunks_per_document
            ):
                continue
            rank = len(items) + 1
            retrieval = {
                "mode": retrieval_mode,
                "rank": rank,
                "rrf_rank": hit.get("_rrf_rank", rank),
                "score": float(hit.get("_score") or 0.0),
                "rerank_score": hit.get("_rerank_score"),
                "rrf_fusion": hit.get("_rrf_fusion", "application_rrf"),
                "index_alias": self.settings.rag.read_alias,
                "embedding_model_id": self.settings.rag.embedding_model_id,
            }
            if model_warning:
                retrieval["degraded_reason"] = model_warning
            items.append(
                {
                    "score": float(hit.get("_score") or 0.0),
                    "document_id": source["document_id"],
                    "chunk_id": source.get("chunk_id", ""),
                    "chunk_no": source.get("chunk_no"),
                    "title": source["title"],
                    "content": source["content"][: self.settings.rag.evidence_snippet_max_chars],
                    "source": source["source"],
                    "source_uri": source_uri,
                    "section_path": source.get("section_path", ""),
                    "updated_at": source.get("updated_at", ""),
                    "retrieval": retrieval,
                }
            )
            chunks_per_document[source_uri] = chunks_per_document.get(source_uri, 0) + 1
            if len(items) >= top_k:
                break
        return items

    def reindex(
        self,
        *,
        knowledge_base_id: str,
        documents: list[dict[str, Any]],
        full_rebuild: bool,
    ) -> ReindexResult:
        source_documents = documents or (seed_knowledge_documents() if full_rebuild else [])
        try:
            self.ensure_ready()
            if full_rebuild:
                index_name = self._create_versioned_index()
                indexed_chunks = self._sync_knowledge_documents(
                    source_documents,
                    target_index=index_name,
                    knowledge_base_id=knowledge_base_id,
                )
                self._validate_index(index_name, expected_minimum=len(source_documents))
                self._switch_aliases(index_name)
                self._cleanup_old_indices(index_name)
            else:
                index_name = self._write_target()
                indexed_chunks = self._sync_knowledge_documents(
                    source_documents,
                    target_index=index_name,
                    knowledge_base_id=knowledge_base_id,
                )
            self._seed_documents_synced = True
            self.mark_available()
        except Exception as exc:
            self.mark_unavailable(exc)
            raise
        return ReindexResult(
            indexed_documents=len(source_documents),
            indexed_chunks=indexed_chunks,
            backend_used=self.backend_name,
            index_name=index_name,
        )

    def _hybrid_search(self, query: str, *, project_key: str | None) -> list[dict[str, Any]]:
        vector = self.models.embed_query(query)
        filters = self._filters(project_key)
        lexical_query: dict[str, Any] = {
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
            "k": self.settings.rag.retrieval_candidate_limit,
            "num_candidates": self.settings.rag.retrieval_num_candidates,
        }
        if filters:
            knn["filter"] = filters
        try:
            response = self._require_client().search(
                index=self.settings.rag.read_alias,
                size=self.settings.rag.retrieval_candidate_limit,
                retriever={
                    "rrf": {
                        "retrievers": [
                            {
                                "retriever": {"standard": {"query": standard_query}},
                                "weight": self.settings.rag.rrf_lexical_weight,
                            },
                            {
                                "retriever": {"knn": knn},
                                "weight": self.settings.rag.rrf_vector_weight,
                            },
                        ],
                        "rank_window_size": self.settings.rag.rrf_rank_window_size,
                        "rank_constant": self.settings.rag.rrf_rank_constant,
                    }
                },
            )
        except ApiError as exc:
            if "Reciprocal Rank Fusion" not in str(exc):
                raise
            return self._client_side_rrf(standard_query, knn)
        return [
            {**hit, "_rrf_rank": rank, "_rrf_fusion": "elasticsearch_native"}
            for rank, hit in enumerate(response["hits"]["hits"], start=1)
        ]

    def _client_side_rrf(
        self,
        standard_query: dict[str, Any],
        knn: dict[str, Any],
    ) -> list[dict[str, Any]]:
        client = self._require_client()
        limit = self.settings.rag.retrieval_candidate_limit
        lexical_hits = client.search(
            index=self.settings.rag.read_alias,
            size=limit,
            query=standard_query,
        )["hits"]["hits"]
        vector_hits = client.search(
            index=self.settings.rag.read_alias,
            size=limit,
            knn=knn,
        )["hits"]["hits"]
        fused: dict[str, dict[str, Any]] = {}
        rank_constant = self.settings.rag.rrf_rank_constant
        for hits, weight in (
            (lexical_hits, self.settings.rag.rrf_lexical_weight),
            (vector_hits, self.settings.rag.rrf_vector_weight),
        ):
            for rank, hit in enumerate(hits, start=1):
                doc_id = str(hit["_id"])
                entry = fused.setdefault(
                    doc_id,
                    {**hit, "_score": 0.0, "_rrf_fusion": "application_rrf"},
                )
                entry["_score"] += weight / (rank_constant + rank)
        ordered = sorted(fused.values(), key=lambda item: item["_score"], reverse=True)
        return [
            {**hit, "_rrf_rank": rank}
            for rank, hit in enumerate(ordered[:limit], start=1)
        ]

    def _lexical_search(self, query: str, *, project_key: str | None) -> list[dict[str, Any]]:
        filters = self._filters(project_key)
        query_payload: dict[str, Any] = {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": query,
                            "fields": ["title^4", "section_path^2", "content", "tags^2"],
                            "operator": "or",
                        }
                    }
                ]
            }
        }
        if filters:
            query_payload["bool"]["filter"] = filters
        response = self._require_client().search(
            index=self.settings.rag.read_alias,
            size=self.settings.rag.retrieval_candidate_limit,
            query=query_payload,
        )
        return response["hits"]["hits"]

    def _rerank(self, query: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
        candidates = hits[: self.settings.rag.reranker_candidate_limit]
        scores = self.models.rerank(
            query,
            [str(hit["_source"].get("content", "")) for hit in candidates],
        )
        semantic_low = min(scores) if scores else 0.0
        semantic_high = max(scores) if scores else 0.0
        semantic_span = semantic_high - semantic_low
        rrf_weight = self.settings.rag.reranker_rrf_weight
        reranked = []
        for hit, score in zip(candidates, scores, strict=True):
            rrf_rank = int(hit.get("_rrf_rank", 1))
            rrf_signal = 1.0 / rrf_rank
            semantic_signal = (
                (score - semantic_low) / semantic_span if semantic_span else 1.0
            )
            reranked.append(
                {
                    **hit,
                    "_rerank_score": score,
                    "_final_rank_score": (
                        rrf_weight * rrf_signal + (1.0 - rrf_weight) * semantic_signal
                    ),
                }
            )
        reranked.sort(key=lambda hit: hit["_final_rank_score"], reverse=True)
        return [*reranked, *hits[self.settings.rag.reranker_candidate_limit :]]

    def _filters(self, project_key: str | None) -> list[dict[str, Any]]:
        return [{"term": {"project_key": project_key}}] if project_key else []

    def _require_client(self) -> Elasticsearch:
        if self._client is None:
            raise RuntimeError("Elasticsearch is required for knowledge retrieval.")
        return self._client

    def _ensure_aliases(self) -> None:
        client = self._require_client()
        if client.indices.exists_alias(name=self.settings.rag.read_alias):
            return
        index_name = self._create_versioned_index()
        self._switch_aliases(index_name)

    def _create_versioned_index(self) -> str:
        index_name = (
            f"{self.settings.rag.index_prefix}-v{self.settings.rag.schema_version}-"
            f"{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:8]}"
        ).lower()
        self._require_client().indices.create(
            index=index_name,
            settings={"index": {"number_of_shards": 1, "number_of_replicas": 0}},
            mappings={
                "properties": {
                    "knowledge_base_id": {"type": "keyword"},
                    "document_id": {"type": "keyword"},
                    "chunk_id": {"type": "keyword"},
                    "chunk_no": {"type": "integer"},
                    "title": {"type": "text"},
                    "section_path": {"type": "text"},
                    "content": {"type": "text"},
                    "content_vector": {
                        "type": "dense_vector",
                        "dims": self.settings.rag.embedding_dimensions,
                        "index": True,
                        "similarity": "cosine",
                    },
                    "source": {"type": "keyword"},
                    "source_uri": {"type": "keyword"},
                    "source_hash": {"type": "keyword"},
                    "tags": {"type": "keyword"},
                    "project_key": {"type": "keyword"},
                    "department_id": {"type": "keyword"},
                    "visibility_scope": {"type": "keyword"},
                    "embedding_model_id": {"type": "keyword"},
                    "embedding_dimension": {"type": "integer"},
                    "schema_version": {"type": "integer"},
                    "updated_at": {"type": "date"},
                }
            },
        )
        return index_name

    def _write_target(self) -> str:
        aliases = self._require_client().indices.get_alias(name=self.settings.rag.write_alias)
        for index_name, metadata in aliases.items():
            if metadata.get("aliases", {}).get(self.settings.rag.write_alias, {}).get(
                "is_write_index", False
            ):
                return index_name
        return next(iter(aliases))

    def _has_indexed_documents(self) -> bool:
        """Return whether the active write index already contains offline data."""

        return int(self._require_client().count(index=self._write_target())["count"]) > 0

    def _switch_aliases(self, index_name: str) -> None:
        client = self._require_client()
        actions: list[dict[str, Any]] = []
        for alias in (self.settings.rag.read_alias, self.settings.rag.write_alias):
            if client.indices.exists_alias(name=alias):
                current = client.indices.get_alias(name=alias)
                actions.extend({"remove": {"index": name, "alias": alias}} for name in current)
        actions.append({"add": {"index": index_name, "alias": self.settings.rag.read_alias}})
        actions.append(
            {
                "add": {
                    "index": index_name,
                    "alias": self.settings.rag.write_alias,
                    "is_write_index": True,
                }
            }
        )
        client.indices.update_aliases(actions=actions)

    def _sync_knowledge_documents(
        self,
        documents: list[dict[str, Any]],
        *,
        target_index: str | None = None,
        knowledge_base_id: str = "kb-tech-support",
    ) -> int:
        if not documents:
            return 0
        client = self._require_client()
        index_name = target_index or self._write_target()
        normalized_documents = [self._normalize_document(document) for document in documents]
        source_uris = [document["source_uri"] for document in normalized_documents]
        client.delete_by_query(
            index=index_name,
            query={"terms": {"source_uri": source_uris}},
            conflicts="proceed",
            refresh=False,
        )
        chunks: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for document in normalized_documents:
            for chunk in chunk_document(
                document,
                token_limit=self.settings.rag.ingestion_chunk_token_limit,
                overlap_tokens=self.settings.rag.ingestion_chunk_overlap_tokens,
            ):
                chunks.append((document, chunk))
        for offset in range(0, len(chunks), self._BULK_CHUNK_BATCH_SIZE):
            chunk_batch = chunks[offset : offset + self._BULK_CHUNK_BATCH_SIZE]
            vectors = self.models.embed_documents(
                [chunk["content"] for _, chunk in chunk_batch]
            )
            if len(vectors) != len(chunk_batch):
                raise RuntimeError("Embedding 数量与知识分片数量不一致。")
            operations: list[dict[str, Any]] = []
            for (document, chunk), vector in zip(chunk_batch, vectors, strict=True):
                operations.append(
                    {"index": {"_index": index_name, "_id": chunk["chunk_id"]}}
                )
                operations.append(
                    {
                        "knowledge_base_id": document.get("knowledge_base_id", knowledge_base_id),
                        "document_id": document["document_id"],
                        "chunk_id": chunk["chunk_id"],
                        "chunk_no": chunk["chunk_no"],
                        "title": document["title"],
                        "section_path": chunk["section_path"],
                        "content": chunk["content"],
                        "content_vector": vector,
                        "source": document.get("source", "markdown"),
                        "source_uri": document["source_uri"],
                        "source_hash": document["source_hash"],
                        "tags": document.get("tags", []),
                        "project_key": document.get(
                            "project_key", self.settings.default_project_key
                        ),
                        "department_id": document.get("department_id", "tech-support"),
                        "visibility_scope": document.get(
                            "visibility_scope", ["tech-support"]
                        ),
                        "embedding_model_id": self.settings.rag.embedding_model_id,
                        "embedding_dimension": self.settings.rag.embedding_dimensions,
                        "schema_version": self.settings.rag.schema_version,
                        "updated_at": document.get("updated_at")
                        or datetime.now(UTC).isoformat(),
                    }
                )
            client.bulk(
                operations=operations,
                refresh=offset + self._BULK_CHUNK_BATCH_SIZE >= len(chunks),
            )
        return len(chunks)

    def _normalize_document(self, document: dict[str, Any]) -> dict[str, Any]:
        body = str(document["body"])
        document_id = str(document["document_id"])
        source_uri = str(document.get("source_uri") or f"seed://{document_id}")
        source_hash = str(document.get("source_hash") or uuid4().hex)
        if not document.get("source_hash"):
            from hashlib import sha256

            source_hash = sha256(body.encode("utf-8")).hexdigest()
        return {
            **document,
            "body": body,
            "document_id": document_id,
            "source_uri": source_uri,
            "source_hash": source_hash,
        }

    def _validate_index(self, index_name: str, *, expected_minimum: int) -> None:
        count = int(self._require_client().count(index=index_name)["count"])
        if expected_minimum and count < expected_minimum:
            raise RuntimeError(
                f"新知识索引校验失败：期望至少 {expected_minimum} 个分片，实际 {count} 个。"
            )

    def _cleanup_old_indices(self, current_index: str) -> None:
        client = self._require_client()
        indexes = sorted(client.indices.get(index=f"{self.settings.rag.index_prefix}-v*").keys())
        removable = indexes[: -self.settings.rag.retained_index_versions]
        for index_name in removable:
            if index_name != current_index:
                client.indices.delete(index=index_name)
