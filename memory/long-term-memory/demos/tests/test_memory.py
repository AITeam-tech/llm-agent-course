from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from datetime import UTC, date, datetime

import pytest
from mem0.configs.base import MemoryConfig

from long_term_memory_demo.config import Settings
from long_term_memory_demo.memory import (
    Mem0MemoryStore,
    MemoryOwnershipError,
    _normalize_memory_text,
)
from long_term_memory_demo.models import MemoryCandidate
from long_term_memory_demo.tools import TeachingOrderTool


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_api_key="test-key",
        llm_base_url="https://example.test/compatible-mode/v1",
        llm_model_id="qwen-plus",
        llm_request_timeout=30,
        elasticsearch_url="http://es.example.test:9200",
        elasticsearch_username="course",
        elasticsearch_password="secret",
        elasticsearch_index="long-term-memory-v1",
        elasticsearch_request_timeout=30,
        elasticsearch_max_retries=3,
        elasticsearch_verify_certs=False,
        embedding_model_id="qwen3.7-text-embedding",
        embedding_dimensions=1024,
        postgres_connection_string="dbname=test",
        memory_top_k=3,
        memory_candidate_limit=20,
        memory_score_threshold=0.7,
        memory_history_db=tmp_path / "history.db",
    )


class FakeVectorStore:
    def __init__(self) -> None:
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        return [
            SimpleNamespace(
                id="mem-1",
                score=0.91,
                payload={
                    "data": "用户喜欢黑色衣服",
                    "user_id": "user-1",
                    "memory_key": "preference.clothing.color",
                },
            ),
            SimpleNamespace(
                id="mem-low",
                score=0.4,
                payload={
                    "data": "低相关记忆",
                    "user_id": "user-1",
                    "memory_key": "preference.food.spicy",
                },
            ),
        ]


class FakeMem0:
    def __init__(self) -> None:
        self.embedding_model = SimpleNamespace(embed=lambda text, action: [0.1] * 1024)
        self.vector_store = FakeVectorStore()
        self.items = {
            "mem-1": {
                "id": "mem-1",
                "memory": "用户喜欢的服装颜色是黑色",
                "user_id": "user-1",
                "metadata": {
                    "memory_key": "preference.clothing.color",
                    "liked_items": ["黑色"],
                    "disliked_items": [],
                },
            }
        }
        self.updated = []
        self.deleted = []

    def get_all(self, *, filters, top_k, show_expired):
        results = [
            item
            for item in self.items.values()
            if item.get("user_id") == filters["user_id"]
            and (
                not filters.get("memory_key")
                or item["metadata"]["memory_key"] == filters["memory_key"]
            )
        ]
        return {"results": results}

    def update(self, memory_id, *, text, metadata):
        self.updated.append((memory_id, text, metadata))
        self.items[memory_id]["memory"] = text
        self.items[memory_id]["metadata"] = metadata

    def add(self, text, *, user_id, metadata, infer):
        assert infer is False
        self.items["mem-new"] = {
            "id": "mem-new",
            "memory": text,
            "user_id": user_id,
            "metadata": metadata,
        }
        return {"results": [{"id": "mem-new"}]}

    def get(self, memory_id):
        return self.items.get(memory_id)

    def delete(self, memory_id):
        self.deleted.append(memory_id)
        self.items.pop(memory_id, None)


class FakeClient:
    def __init__(self) -> None:
        self.indices = SimpleNamespace(refresh=self._refresh)
        self.refreshed_indices = []

    def _refresh(self, *, index):
        self.refreshed_indices.append(index)

    def info(self):
        return {"version": {"number": "8.17.0"}}


def _store(tmp_path: Path, memory: FakeMem0 | None = None) -> Mem0MemoryStore:
    return Mem0MemoryStore(
        _settings(tmp_path),
        client=FakeClient(),
        memory=memory or FakeMem0(),
        initialize_index=False,
    )


def test_search_uses_mem0_vector_adapter_without_keyword_search(tmp_path: Path):
    memory = FakeMem0()
    store = _store(tmp_path, memory)

    result = store.search("推荐衣服", user_id="user-1")

    assert [item.id for item in result] == ["mem-1"]
    assert memory.vector_store.calls[0]["filters"] == {"user_id": "user-1"}
    assert memory.vector_store.calls[0]["top_k"] == 20


def test_apply_candidates_updates_existing_memory_key(tmp_path: Path):
    memory = FakeMem0()
    client = FakeClient()
    store = Mem0MemoryStore(
        _settings(tmp_path),
        client=client,
        memory=memory,
        initialize_index=False,
    )

    events = store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.clothing.color",
                text="用户喜欢白色衣服",
                liked_items=("白色",),
            )
        ],
    )

    assert events[0].event == "UPDATE"
    assert events[0].id == "mem-1"
    assert memory.updated[0][1] == "用户喜欢的服装颜色是黑色、白色"
    assert client.refreshed_indices == ["long-term-memory-v1"]


def test_apply_candidates_rejects_key_outside_fixed_schema(tmp_path: Path):
    store = _store(tmp_path)

    with pytest.raises(ValueError, match="Unsupported memory_key"):
        store.apply_candidates(
            user_id="user-1",
            candidates=[
                MemoryCandidate(
                    memory_key="preference.food.fruit",
                    text="用户喜欢水果",
                )
            ],
        )


def test_food_preferences_merge_multiple_liked_items(tmp_path: Path):
    memory = FakeMem0()
    memory.items = {}
    store = _store(tmp_path, memory)

    first = store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.food.category",
                liked_items=("螺蛳粉",),
            )
        ],
    )
    second = store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.food.category",
                liked_items=("西瓜",),
            )
        ],
    )

    record = store.list(user_id="user-1", memory_key="preference.food.category")[0]
    assert first[0].event == "ADD"
    assert second[0].event == "UPDATE"
    assert second[0].id == first[0].id
    assert record.text == "用户喜欢吃螺蛳粉、西瓜"
    assert record.liked_items == ("螺蛳粉", "西瓜")


def test_food_dislike_moves_item_out_of_liked_collection(tmp_path: Path):
    memory = FakeMem0()
    memory.items = {}
    store = _store(tmp_path, memory)
    store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.food.category",
                liked_items=("螺蛳粉", "西瓜"),
            )
        ],
    )

    store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.food.category",
                disliked_items=("西瓜",),
            )
        ],
    )

    record = store.list(user_id="user-1", memory_key="preference.food.category")[0]
    assert record.text == "用户喜欢吃螺蛳粉；不喜欢吃西瓜"
    assert record.liked_items == ("螺蛳粉",)
    assert record.disliked_items == ("西瓜",)


def test_food_update_migrates_legacy_text_to_collection(tmp_path: Path):
    memory = FakeMem0()
    memory.items = {
        "food-old": {
            "id": "food-old",
            "memory": "用户喜欢吃螺蛳粉",
            "user_id": "user-1",
            "metadata": {"memory_key": "preference.food.category"},
        }
    }
    store = _store(tmp_path, memory)

    store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.food.category",
                liked_items=("西瓜",),
            )
        ],
    )

    record = store.list(user_id="user-1", memory_key="preference.food.category")[0]
    assert record.id == "food-old"
    assert record.text == "用户喜欢吃螺蛳粉、西瓜"
    assert record.liked_items == ("螺蛳粉", "西瓜")


@pytest.mark.parametrize(
    ("memory_key", "raw_text", "expected"),
    [
        (
            "preference.clothing.color",
            "蓝色",
            "用户的服装颜色偏好是蓝色",
        ),
        (
            "preference.clothing.top.size",
            "L",
            "用户的上衣尺码是 L 码",
        ),
        (
            "preference.delivery.method",
            "菜鸟驿站",
            "用户的配送或取件偏好是菜鸟驿站",
        ),
        (
            "preference.food.spicy",
            "不吃辣",
            "用户的辣味偏好是不吃辣",
        ),
    ],
)
def test_memory_text_includes_category_context(memory_key, raw_text, expected):
    assert _normalize_memory_text(memory_key, raw_text) == expected


def test_memory_text_keeps_complete_user_sentence():
    assert (
        _normalize_memory_text(
            "preference.clothing.top.size", "用户通常穿 XL 码"
        )
        == "用户通常穿 XL 码"
    )


def test_new_memory_stores_observation_evidence(tmp_path: Path):
    memory = FakeMem0()
    store = _store(tmp_path, memory)
    observed_at = datetime(2026, 8, 18, 12, 0, tzinfo=UTC)

    store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.clothing.top.size",
                text="L",
            )
        ],
        source_thread_id="session-a",
        observed_at=observed_at,
    )

    metadata = memory.items["mem-new"]["metadata"]
    assert metadata["source_thread_id"] == "session-a"
    assert metadata["observed_at"] == "2026-08-18T12:00:00+00:00"


def test_delete_action_removes_matching_memory_key(tmp_path: Path):
    memory = FakeMem0()
    store = _store(tmp_path, memory)

    events = store.apply_candidates(
        user_id="user-1",
        candidates=[
            MemoryCandidate(
                memory_key="preference.clothing.color",
                action="DELETE",
            )
        ],
    )

    assert events[0].event == "DELETE"
    assert memory.deleted == ["mem-1"]


def test_delete_rejects_another_user(tmp_path: Path):
    store = _store(tmp_path)

    with pytest.raises(MemoryOwnershipError):
        store.delete(user_id="user-2", memory_id="mem-1")


def test_order_tool_matches_yesterdays_shoes_without_order_id():
    result = TeachingOrderTool(today=date(2026, 9, 4)).query(
        "昨天买的鞋怎么还不发货？", user_id="customer-1001"
    )

    assert "ORD-2026-003" in result
    assert "商家尚未发货" in result


def test_order_tool_does_not_expose_another_users_order():
    result = TeachingOrderTool(today=date(2026, 9, 4)).query(
        "昨天买的鞋怎么还不发货？", user_id="customer-2002"
    )

    assert "ORD-2026-003" not in result


def test_custom_knn_query_contains_user_and_expiration_filters(tmp_path: Path):
    store = _store(tmp_path)
    query = store._knn_query(
        [0.1] * 1024,
        20,
        {"user_id": "user-1"},
    )

    filters = query["knn"]["filter"]["bool"]["filter"]
    assert {"term": {"metadata.user_id": "user-1"}} in filters
    assert query["knn"]["num_candidates"] == 60

    config = MemoryConfig(**store._mem0_config())
    assert config.vector_store.provider == "elasticsearch"
    assert config.vector_store.config.collection_name == "long-term-memory-v1"
    assert config.embedder.config["embedding_dims"] == 1024
