from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from threading import RLock
from typing import Any, Protocol
from urllib.parse import urlsplit

from elasticsearch import Elasticsearch
from mem0 import Memory

from .config import ConfigurationError, Settings
from .models import MemoryCandidate, MemoryMutation, MemoryRecord

_MEMORY_TEXT_TEMPLATES = {
    "preference.clothing.color": "用户的服装颜色偏好是{value}",
    "preference.clothing.size": "用户的服装尺码偏好是 {value}",
    "preference.delivery.method": "用户的配送或取件偏好是{value}",
    "preference.food.spicy": "用户的辣味偏好是{value}",
}


class MemoryUnavailableError(RuntimeError):
    pass


class MemoryNotFoundError(ValueError):
    pass


class MemoryOwnershipError(PermissionError):
    pass


class MemoryBackend(Protocol):
    def search(self, query: str, *, user_id: str) -> list[MemoryRecord]: ...

    def list(
        self, *, user_id: str, memory_key: str | None = None
    ) -> list[MemoryRecord]: ...

    def apply_candidates(
        self,
        *,
        user_id: str,
        candidates: Sequence[MemoryCandidate],
        source_thread_id: str | None = None,
        observed_at: datetime | None = None,
    ) -> list[MemoryMutation]: ...

    def delete(self, *, user_id: str, memory_id: str) -> None: ...

    def health(self) -> dict[str, str]: ...


class Mem0MemoryStore:
    """Mem0 CRUD backed by one Elasticsearch KNN index."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Elasticsearch | Any | None = None,
        memory: Memory | Any | None = None,
        initialize_index: bool = True,
    ) -> None:
        self.settings = settings
        self._lock = RLock()
        self._client = client or Elasticsearch(
            settings.elasticsearch_url,
            basic_auth=(
                settings.elasticsearch_username,
                settings.elasticsearch_password,
            ),
            verify_certs=settings.elasticsearch_verify_certs,
            request_timeout=settings.elasticsearch_request_timeout,
            max_retries=settings.elasticsearch_max_retries,
            retry_on_timeout=True,
        )
        if initialize_index:
            self._ensure_index()
        if memory is None:
            settings.memory_history_db.parent.mkdir(parents=True, exist_ok=True)
            memory = Memory.from_config(self._mem0_config())
        self._memory = memory

    def health(self) -> dict[str, str]:
        try:
            info = self._client.info()
        except Exception as exc:
            raise MemoryUnavailableError("Elasticsearch is unavailable") from exc
        version = str(info.get("version", {}).get("number", "unknown"))
        return {"status": "ok", "version": version}

    def search(self, query: str, *, user_id: str) -> list[MemoryRecord]:
        try:
            vector = self._memory.embedding_model.embed(query, "search")
            results = self._memory.vector_store.search(
                query=query,
                vectors=vector,
                top_k=self.settings.memory_candidate_limit,
                filters={"user_id": user_id},
            )
        except Exception as exc:
            raise MemoryUnavailableError("Long-term memory search failed") from exc

        records = [self._record_from_output(item) for item in results]
        active = [
            record
            for record in records
            if record.score is not None
            and record.score >= self.settings.memory_score_threshold
            and not _is_expired(record.expires_at)
        ]
        return active[: self.settings.memory_top_k]

    def list(
        self, *, user_id: str, memory_key: str | None = None
    ) -> list[MemoryRecord]:
        filters = {"user_id": user_id}
        if memory_key:
            filters["memory_key"] = memory_key
        try:
            result = self._memory.get_all(
                filters=filters,
                top_k=100,
                show_expired=True,
            )
        except Exception as exc:
            raise MemoryUnavailableError("Long-term memory listing failed") from exc
        records = [self._record_from_dict(item) for item in result.get("results", [])]
        return [record for record in records if not _is_expired(record.expires_at)]

    def apply_candidates(
        self,
        *,
        user_id: str,
        candidates: Sequence[MemoryCandidate],
        source_thread_id: str | None = None,
        observed_at: datetime | None = None,
    ) -> list[MemoryMutation]:
        mutations: list[MemoryMutation] = []
        changed = False
        with self._lock:
            for candidate in candidates:
                existing = self.list(
                    user_id=user_id,
                    memory_key=candidate.memory_key,
                )
                if candidate.action == "DELETE":
                    try:
                        for record in existing:
                            self._memory.delete(record.id)
                            changed = True
                            mutations.append(
                                MemoryMutation(
                                    id=record.id,
                                    memory_key=candidate.memory_key,
                                    event="DELETE",
                                )
                            )
                    except Exception as exc:
                        raise MemoryUnavailableError(
                            "Long-term memory deletion failed"
                        ) from exc
                    continue
                expires_at = (
                    candidate.expires_at.astimezone(UTC).isoformat()
                    if candidate.expires_at
                    else None
                )
                metadata: dict[str, Any] = {
                    "memory_key": candidate.memory_key,
                    "expires_at": expires_at,
                }
                if source_thread_id:
                    metadata["source_thread_id"] = source_thread_id
                if observed_at:
                    metadata["observed_at"] = observed_at.astimezone(UTC).isoformat()
                memory_text = _normalize_memory_text(
                    candidate.memory_key, candidate.text
                )
                try:
                    if existing:
                        primary = existing[0]
                        if (
                            primary.text == memory_text
                            and primary.expires_at == expires_at
                        ):
                            mutations.append(
                                MemoryMutation(
                                    id=primary.id,
                                    memory_key=candidate.memory_key,
                                    event="NOOP",
                                )
                            )
                        else:
                            self._memory.update(
                                primary.id,
                                text=memory_text,
                                metadata=metadata,
                            )
                            changed = True
                            mutations.append(
                                MemoryMutation(
                                    id=primary.id,
                                    memory_key=candidate.memory_key,
                                    event="UPDATE",
                                )
                            )
                        for duplicate in existing[1:]:
                            self._memory.delete(duplicate.id)
                            changed = True
                        continue

                    result = self._memory.add(
                        memory_text,
                        user_id=user_id,
                        metadata=metadata,
                        infer=False,
                    )
                    created = result.get("results", [])
                    if not created:
                        raise MemoryUnavailableError(
                            "Mem0 did not return a created memory"
                        )
                    changed = True
                    mutations.append(
                        MemoryMutation(
                            id=str(created[0]["id"]),
                            memory_key=candidate.memory_key,
                            event="ADD",
                        )
                    )
                except MemoryUnavailableError:
                    raise
                except Exception as exc:
                    raise MemoryUnavailableError(
                        "Long-term memory write failed"
                    ) from exc
            if changed:
                self._refresh_index()
        return mutations

    def delete(self, *, user_id: str, memory_id: str) -> None:
        try:
            memory = self._memory.get(memory_id)
        except Exception as exc:
            raise MemoryUnavailableError("Long-term memory lookup failed") from exc
        if not memory:
            raise MemoryNotFoundError(f"Memory {memory_id} was not found")
        if memory.get("user_id") != user_id:
            raise MemoryOwnershipError("Memory does not belong to this user")
        try:
            self._memory.delete(memory_id)
            self._refresh_index()
        except Exception as exc:
            raise MemoryUnavailableError("Long-term memory deletion failed") from exc

    def _refresh_index(self) -> None:
        try:
            self._client.indices.refresh(index=self.settings.elasticsearch_index)
        except Exception as exc:
            raise MemoryUnavailableError(
                "Long-term memory index refresh failed"
            ) from exc

    def _ensure_index(self) -> None:
        try:
            exists = bool(
                self._client.indices.exists(index=self.settings.elasticsearch_index)
            )
            if not exists:
                self._client.indices.create(
                    index=self.settings.elasticsearch_index,
                    mappings=_index_mappings(self.settings.embedding_dimensions),
                )
                return
            mapping = self._client.indices.get_mapping(
                index=self.settings.elasticsearch_index
            )
            index_mapping = next(iter(mapping.values()))
            vector = index_mapping["mappings"]["properties"]["vector"]
            actual_dimensions = int(vector["dims"])
        except (KeyError, StopIteration, TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"{self.settings.elasticsearch_index} has an incompatible mapping"
            ) from exc
        except Exception as exc:
            raise MemoryUnavailableError(
                "Elasticsearch index initialization failed"
            ) from exc
        if actual_dimensions != self.settings.embedding_dimensions:
            raise ConfigurationError(
                f"{self.settings.elasticsearch_index} vector dims={actual_dimensions}, "
                f"expected {self.settings.embedding_dimensions}"
            )
        try:
            self._client.indices.put_mapping(
                index=self.settings.elasticsearch_index,
                properties={
                    "metadata": {
                        "properties": _metadata_properties(),
                    }
                },
            )
        except Exception as exc:
            raise MemoryUnavailableError(
                "Elasticsearch metadata mapping update failed"
            ) from exc

    def _mem0_config(self) -> dict[str, Any]:
        parsed = urlsplit(self.settings.elasticsearch_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ConfigurationError("ELASTICSEARCH_URL must be an HTTP(S) URL")
        if parsed.path not in {"", "/"}:
            raise ConfigurationError("ELASTICSEARCH_URL must not contain a path")
        port = parsed.port or (443 if parsed.scheme == "https" else 9200)
        host = f"{parsed.scheme}://{parsed.hostname}"
        return {
            "version": "v1.1",
            "history_db_path": str(self.settings.memory_history_db),
            "llm": {
                "provider": "openai",
                "config": {
                    "model": self.settings.llm_model_id,
                    "api_key": self.settings.llm_api_key,
                    "openai_base_url": self.settings.llm_base_url,
                    "temperature": 0,
                },
            },
            "embedder": {
                "provider": "openai",
                "config": {
                    "model": self.settings.embedding_model_id,
                    "api_key": self.settings.llm_api_key,
                    "openai_base_url": self.settings.llm_base_url,
                    "embedding_dims": self.settings.embedding_dimensions,
                },
            },
            "vector_store": {
                "provider": "elasticsearch",
                "config": {
                    "collection_name": self.settings.elasticsearch_index,
                    "host": host,
                    "port": port,
                    "user": self.settings.elasticsearch_username,
                    "password": self.settings.elasticsearch_password,
                    "embedding_model_dims": self.settings.embedding_dimensions,
                    "verify_certs": self.settings.elasticsearch_verify_certs,
                    "auto_create_index": False,
                    "custom_search_query": self._knn_query,
                },
            },
        }

    def _knn_query(
        self,
        vectors: list[float],
        top_k: int,
        filters: dict[str, Any] | None,
    ) -> dict[str, Any]:
        filter_clauses = []
        for key, value in (filters or {}).items():
            if key not in {"user_id", "memory_key"}:
                raise ValueError(f"Unsupported memory filter: {key}")
            filter_clauses.append({"term": {f"metadata.{key}": value}})
        filter_clauses.append(
            {
                "bool": {
                    "should": [
                        {
                            "bool": {
                                "must_not": [
                                    {"exists": {"field": "metadata.expires_at"}}
                                ]
                            }
                        },
                        {"range": {"metadata.expires_at": {"gt": "now"}}},
                    ],
                    "minimum_should_match": 1,
                }
            }
        )
        return {
            "size": top_k,
            "knn": {
                "field": "vector",
                "query_vector": vectors,
                "k": top_k,
                "num_candidates": max(50, top_k * 3),
                "filter": {"bool": {"filter": filter_clauses}},
            },
        }

    @staticmethod
    def _record_from_output(item: Any) -> MemoryRecord:
        payload = item.payload or {}
        return MemoryRecord(
            id=str(item.id),
            text=str(payload.get("data", "")),
            memory_key=str(payload.get("memory_key", "")),
            score=float(item.score) if item.score is not None else None,
            created_at=payload.get("created_at"),
            updated_at=payload.get("updated_at"),
            expires_at=payload.get("expires_at"),
            observed_at=payload.get("observed_at"),
            source_thread_id=payload.get("source_thread_id"),
        )

    @staticmethod
    def _record_from_dict(item: dict[str, Any]) -> MemoryRecord:
        metadata = item.get("metadata") or {}
        return MemoryRecord(
            id=str(item.get("id", "")),
            text=str(item.get("memory", "")),
            memory_key=str(metadata.get("memory_key", "")),
            score=float(item["score"]) if item.get("score") is not None else None,
            created_at=item.get("created_at"),
            updated_at=item.get("updated_at"),
            expires_at=metadata.get("expires_at"),
            observed_at=metadata.get("observed_at"),
            source_thread_id=metadata.get("source_thread_id"),
        )


def _index_mappings(dimensions: int) -> dict[str, Any]:
    return {
        "dynamic": False,
        "properties": {
            "vector": {
                "type": "dense_vector",
                "dims": dimensions,
                "index": True,
                "similarity": "cosine",
            },
            "metadata": {
                "type": "object",
                "dynamic": False,
                "properties": _metadata_properties(),
            },
        },
    }


def _metadata_properties() -> dict[str, Any]:
    return {
        "data": {"type": "text"},
        "user_id": {"type": "keyword"},
        "memory_key": {"type": "keyword"},
        "created_at": {"type": "date"},
        "updated_at": {"type": "date"},
        "expires_at": {"type": "date"},
        "observed_at": {"type": "date"},
        "source_thread_id": {"type": "keyword"},
    }


def _normalize_memory_text(memory_key: str, text: str) -> str:
    value = " ".join(text.split())
    if value.startswith("我"):
        value = "用户" + value[1:]
    if value.startswith("用户"):
        return value
    if memory_key == "preference.clothing.size" and not value.endswith("码"):
        value = f"{value} 码"
    template = _MEMORY_TEXT_TEMPLATES.get(memory_key)
    return template.format(value=value) if template else value


def _is_expired(value: str | None) -> bool:
    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed <= datetime.now(UTC)
