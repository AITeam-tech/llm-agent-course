"""长期记忆存储层：封装 Mem0、Embedding 和 Elasticsearch 的边界。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from threading import RLock
from typing import Any, Protocol
from urllib.parse import urlsplit

from elasticsearch import Elasticsearch
from mem0 import Memory

from .config import ConfigurationError, Settings
from .memory_keys import (
    ALLOWED_MEMORY_KEYS,
    COLLECTION_MEMORY_KEYS,
    COLLECTION_TEXT_LABELS,
    MEMORY_TEXT_TEMPLATES,
)
from .models import MemoryCandidate, MemoryMutation, MemoryRecord

_LEGACY_COLLECTION_PREFERENCE = re.compile(
    r"^(?:用户)?(?P<negative>不)?(?:喜欢|爱|关注)(?:吃|打)?(?P<items>.+)$"
)
_CollectionPreferences = tuple[tuple[str, ...], tuple[str, ...]]


class MemoryUnavailableError(RuntimeError):
    pass


class MemoryNotFoundError(ValueError):
    pass


class MemoryOwnershipError(PermissionError):
    pass


class MemoryBackend(Protocol):
    """图编排层依赖的最小存储接口，便于测试时替换为内存实现。"""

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
    """使用单个 Elasticsearch KNN 索引实现 Mem0 长期记忆 CRUD。

    Mem0 负责生成向量、构造记忆文档和维护内部历史；本类负责业务允许的
    memory_key、用户隔离、冲突更新、过期过滤、证据 metadata 和异常语义。
    """

    def __init__(
        self,
        settings: Settings,
        *,
        client: Elasticsearch | Any | None = None,
        memory: Memory | Any | None = None,
        initialize_index: bool = True,
    ) -> None:
        self.settings = settings
        # 同一用户的同一 memory_key 必须按“读取旧值 -> 决定变更 -> 写入”执行。
        # RLock 保证进程内并发请求不会同时创建两条相同类别的记忆。
        self._lock = RLock()
        # 直接 ES client 用于索引初始化、健康检查和 refresh；实际向量 CRUD
        # 仍通过下方 Mem0 实例完成，避免维护两套文档格式。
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
            # Mem0 的 SQLite history 仅是框架运行历史，不是业务长期记忆数据。
            settings.memory_history_db.parent.mkdir(parents=True, exist_ok=True)
            memory = Memory.from_config(self._mem0_config())
        self._memory = memory

    def health(self) -> dict[str, str]:
        """验证 ES 连通性，并返回实际服务端版本。"""

        try:
            info = self._client.info()
        except Exception as exc:
            raise MemoryUnavailableError("Elasticsearch is unavailable") from exc
        version = str(info.get("version", {}).get("number", "unknown"))
        return {"status": "ok", "version": version}

    def search(self, query: str, *, user_id: str) -> list[MemoryRecord]:
        """执行用户隔离的向量召回，再应用分数、过期和数量限制。"""

        try:
            # 使用与写入相同的 Mem0 embedder，确保查询向量的维度和语义空间一致。
            vector = self._memory.embedding_model.embed(query, "search")
            results = self._memory.vector_store.search(
                query=query,
                vectors=vector,
                top_k=self.settings.memory_candidate_limit,
                filters={"user_id": user_id},
            )
        except Exception as exc:
            raise MemoryUnavailableError("Long-term memory search failed") from exc

        # ES KNN 先取较大的候选集合，再由应用阈值筛选，最后截取真正交给 LLM
        # 的 top_k。这样可独立调节 ANN 候选规模和 Prompt 中的记忆数量。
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
        """按用户列出有效记忆，可选精确限定一个 memory_key。"""

        filters = {"user_id": user_id}
        if memory_key:
            filters["memory_key"] = memory_key
        try:
            # show_expired=True 让 Mem0 不先做自己的生命周期判断；应用统一使用
            # expires_at 过滤，避免不同版本的 expiration 字段语义不一致。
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
        """原子化应用一组候选，并返回 ADD/UPDATE/DELETE/NOOP 事件。

        每个用户的每个 memory_key 最终只保留一条记录。只有真实内容变化才更新
        observed_at；相同内容的 NOOP 不会把一次普通查询误记为新的偏好表达。
        """

        mutations: list[MemoryMutation] = []
        changed = False
        with self._lock:
            for candidate in candidates:
                if candidate.memory_key not in ALLOWED_MEMORY_KEYS:
                    raise ValueError(
                        f"Unsupported memory_key: {candidate.memory_key}"
                    )
                # memory_key 是冲突更新键。用户把尺码从 L 改成 M 时更新原 ID，
                # 而不是增加第二条互相矛盾的尺码记忆。
                existing = self.list(
                    user_id=user_id,
                    memory_key=candidate.memory_key,
                )
                if candidate.action == "DELETE":
                    # 删除动作按类别清理全部历史重复项。即使旧版本曾产生重复数据，
                    # 用户的一次明确删除也应让该类别彻底消失。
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
                collection_preferences: _CollectionPreferences | None = None
                if candidate.memory_key in COLLECTION_MEMORY_KEYS:
                    primary = existing[0] if existing else None
                    liked_items = primary.liked_items if primary else ()
                    disliked_items = primary.disliked_items if primary else ()
                    if primary and not liked_items and not disliked_items:
                        liked_items, disliked_items = _legacy_collection_preferences(
                            candidate.memory_key, primary.text
                        )
                    collection_preferences = _merge_collection_preference(
                        liked_items,
                        disliked_items,
                        candidate.liked_items,
                        candidate.disliked_items,
                    )
                expires_at = (
                    candidate.expires_at.astimezone(UTC).isoformat()
                    if candidate.expires_at
                    else None
                )
                # observed_at/source_thread_id 是用户表达的来源证据；created_at 和
                # updated_at 由 Mem0 生成，只描述存储文档本身的生命周期。
                metadata: dict[str, Any] = {
                    "memory_key": candidate.memory_key,
                    "expires_at": expires_at,
                }
                if source_thread_id:
                    metadata["source_thread_id"] = source_thread_id
                if observed_at:
                    metadata["observed_at"] = observed_at.astimezone(UTC).isoformat()
                if collection_preferences is not None:
                    metadata["liked_items"] = list(collection_preferences[0])
                    metadata["disliked_items"] = list(collection_preferences[1])
                # 不能只向量化“L”或“蓝色”这类短值。补充类别语义后，“我的尺码”
                # 与“用户的服装尺码偏好是 L 码”才能获得稳定的相似度。
                memory_text = (
                    _collection_memory_text(
                        candidate.memory_key, *collection_preferences
                    )
                    if collection_preferences is not None
                    else _normalize_memory_text(candidate.memory_key, candidate.text)
                )
                try:
                    if existing:
                        primary = existing[0]
                        if (
                            primary.text == memory_text
                            and primary.expires_at == expires_at
                            and (
                                collection_preferences is None
                                or (
                                    primary.liked_items == collection_preferences[0]
                                    and primary.disliked_items
                                    == collection_preferences[1]
                                )
                            )
                        ):
                            # 内容未变化时保留原 observed_at，防止候选提取器从
                            # “我的尺码？”这类查询中重复抽取并篡改真实证据时间。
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
                            # 兼容清理由旧版本或并发写入遗留的重复记录。
                            self._memory.delete(duplicate.id)
                            changed = True
                        continue

                    result = self._memory.add(
                        memory_text,
                        user_id=user_id,
                        metadata=metadata,
                        # 候选已经经过应用白名单和交易事实过滤。关闭 Mem0 infer，
                        # 避免框架再次从文本隐式提取实体或写入业务状态。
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
                # ES 默认近实时可见。显式 refresh 提供本 Demo 所需的 read-after-write，
                # 否则聊天接口返回后页面立即 GET 可能短暂显示 0 条记忆。
                self._refresh_index()
        return mutations

    def delete(self, *, user_id: str, memory_id: str) -> None:
        """按 ID 删除记忆，并在删除前验证文档所有者。"""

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
        """让本轮写入立即可被后续列表和向量查询看见。"""

        try:
            self._client.indices.refresh(index=self.settings.elasticsearch_index)
        except Exception as exc:
            raise MemoryUnavailableError(
                "Long-term memory index refresh failed"
            ) from exc

    def _ensure_index(self) -> None:
        """创建或校验索引，并以兼容方式补充新增 metadata 映射。"""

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
        # dense_vector 维度无法原地修改。模型维度变化时必须换新索引并重建向量，
        # 不能让 ES 在第一次写入时才以难理解的维度错误失败。
        if actual_dimensions != self.settings.embedding_dimensions:
            raise ConfigurationError(
                f"{self.settings.elasticsearch_index} vector dims={actual_dimensions}, "
                f"expected {self.settings.embedding_dimensions}"
            )
        try:
            # metadata 可以向现有索引增量添加字段，因此每次启动都幂等补齐映射。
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
        """生成 Mem0 配置，并强制其复用项目预创建的 ES 索引。"""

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
        """构造带用户/类别隔离和过期约束的 ES KNN 查询。"""

        filter_clauses = []
        for key, value in (filters or {}).items():
            if key not in {"user_id", "memory_key"}:
                raise ValueError(f"Unsupported memory filter: {key}")
            filter_clauses.append({"term": {f"metadata.{key}": value}})
        # expires_at 缺失表示长期有效；存在时只允许尚未到期的记录参加 ANN。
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
        """把 Mem0 vector_store.search 的 OutputData 转成领域对象。"""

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
            liked_items=_metadata_items(payload.get("liked_items")),
            disliked_items=_metadata_items(payload.get("disliked_items")),
        )

    @staticmethod
    def _record_from_dict(item: dict[str, Any]) -> MemoryRecord:
        """把 Mem0 get/get_all 的字典格式转成同一个领域对象。"""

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
            liked_items=_metadata_items(metadata.get("liked_items")),
            disliked_items=_metadata_items(metadata.get("disliked_items")),
        )


def _index_mappings(dimensions: int) -> dict[str, Any]:
    """定义受控 ES mapping；dynamic=False 防止任意模型字段污染索引。"""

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
    """集中维护新建索引和存量索引升级共用的 metadata 字段。"""

    return {
        "data": {"type": "text"},
        "user_id": {"type": "keyword"},
        "memory_key": {"type": "keyword"},
        "created_at": {"type": "date"},
        "updated_at": {"type": "date"},
        "expires_at": {"type": "date"},
        "observed_at": {"type": "date"},
        "source_thread_id": {"type": "keyword"},
        "liked_items": {"type": "keyword"},
        "disliked_items": {"type": "keyword"},
    }


def _normalize_memory_text(memory_key: str, text: str) -> str:
    """把短偏好值扩写为适合向量检索、同时可直接展示的完整句子。"""

    value = " ".join(text.split())
    if value.startswith("我"):
        value = "用户" + value[1:]
    if value.startswith("用户"):
        return value
    if memory_key in {
        "preference.clothing.size",
        "preference.clothing.top.size",
        "preference.clothing.bottom.size",
        "preference.shoes.size",
    } and not value.endswith("码"):
        value = f"{value} 码"
    template = MEMORY_TEXT_TEMPLATES.get(memory_key)
    return template.format(value=value) if template else value


def _merge_collection_preference(
    liked_items: Sequence[str],
    disliked_items: Sequence[str],
    new_liked_items: Sequence[str],
    new_disliked_items: Sequence[str],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """将本轮饮食偏好合并到已有集合，并清除相反偏好。"""

    if not new_liked_items and not new_disliked_items:
        raise ValueError("Collection preference requires liked or disliked items")
    liked = list(dict.fromkeys(liked_items))
    disliked = list(dict.fromkeys(disliked_items))
    for item in new_liked_items:
        if item in disliked:
            disliked.remove(item)
        if item not in liked:
            liked.append(item)
    for item in new_disliked_items:
        if item in liked:
            liked.remove(item)
        if item not in disliked:
            disliked.append(item)
    return tuple(liked), tuple(disliked)


def _collection_memory_text(
    memory_key: str,
    liked_items: Sequence[str],
    disliked_items: Sequence[str],
) -> str:
    liked_label, disliked_label = COLLECTION_TEXT_LABELS[memory_key]
    parts = []
    if liked_items:
        parts.append(f"用户{liked_label}{'、'.join(liked_items)}")
    if disliked_items:
        prefix = f"用户{disliked_label}" if not parts else disliked_label
        parts.append(f"{prefix}{'、'.join(disliked_items)}")
    return "；".join(parts)


def _legacy_collection_preferences(
    memory_key: str, text: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """读取集合字段上线前的简单偏好文本。"""

    liked: list[str] = []
    disliked: list[str] = []
    liked_label, disliked_label = COLLECTION_TEXT_LABELS[memory_key]
    for clause in re.split(r"[；;。]", text):
        normalized = clause.strip()
        if normalized.startswith(f"用户{liked_label}"):
            raw_items = normalized.removeprefix(f"用户{liked_label}")
            negative = False
        elif normalized.startswith(f"用户{disliked_label}"):
            raw_items = normalized.removeprefix(f"用户{disliked_label}")
            negative = True
        elif normalized.startswith(disliked_label):
            raw_items = normalized.removeprefix(disliked_label)
            negative = True
        else:
            match = _LEGACY_COLLECTION_PREFERENCE.fullmatch(normalized)
            if not match:
                continue
            raw_items = match.group("items")
            negative = bool(match.group("negative"))
        target = disliked if negative else liked
        values = re.split(r"[、，,]|和|以及", raw_items)
        target.extend(value.strip() for value in values if value.strip())
    return tuple(dict.fromkeys(liked)), tuple(dict.fromkeys(disliked))


def _metadata_items(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if str(item).strip())


def _is_expired(value: str | None) -> bool:
    """判断 ISO 时间是否过期；非法时间按已过期处理，避免脏数据被召回。"""

    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed <= datetime.now(UTC)
