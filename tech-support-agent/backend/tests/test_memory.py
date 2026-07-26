from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tech_support_agent.config import _MemoryConfig
from tech_support_agent.memory import MemorySearchResult, MemoryService
from tech_support_agent.schemas import ChatRequest
from tech_support_agent.workflow import AgentWorkflow


class FakeMemoryClient:
    def __init__(self) -> None:
        self.search_payloads: list[dict[str, Any]] = []
        self.write_payloads: list[dict[str, Any]] = []
        self.created: list[dict[str, Any]] = []

    def create_memory_store(self, payload: dict[str, Any]) -> None:
        self.created.append(payload)

    def search_memories(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.search_payloads.append(payload)
        return {
            "results": [
                {"score": 0.96, "unit": {"text": "用户偏好简洁的排障结论。"}},
                {"score": 0.83, "unit": {"text": "用户常关注 TK1002 的任务日志。"}},
            ]
        }

    def add_memories(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.write_payloads.append(payload)
        return {"results": []}


def _enabled_settings(app_settings):
    return app_settings.with_overrides(
        memory=replace(
            app_settings.memory,
            enabled=True,
            access_key_id="test-access-key-id",
            access_key_secret="test-access-key-secret",
            ots_endpoint="https://example.cn-beijing.ots.aliyuncs.com",
            ots_instance_name="memory-test",
            tenant_id="internal-test",
            agent_id="tech_support_agent",
        )
    )


def test_memory_service_uses_official_scope_and_async_messages(app_settings):
    fake_client = FakeMemoryClient()
    settings = _enabled_settings(app_settings)
    client_options: dict[str, Any] = {}

    def client_factory(*args: Any, **kwargs: Any) -> FakeMemoryClient:
        client_options["args"] = args
        client_options.update(kwargs)
        return fake_client

    service = MemoryService(settings, client_factory=client_factory)

    result = service.search("我的排障偏好是什么？")
    write_error = service.write_turn(
        thread_id="thread-123",
        user_query="请记住我偏好简洁结论",
        assistant_answer="已记住。",
        trace_id="trace-123",
    )
    service.create_memory_store()

    assert write_error is None
    assert client_options["socket_timeout"] == settings.memory.request_timeout_seconds
    assert client_options["args"] == (
        settings.memory.ots_endpoint,
        "test-access-key-id",
        "test-access-key-secret",
        settings.memory.ots_instance_name,
    )
    assert [item["text"] for item in result.memories] == [
        "用户偏好简洁的排障结论。",
        "用户常关注 TK1002 的任务日志。",
    ]
    assert fake_client.search_payloads == [
        {
            "memoryStoreName": settings.memory.memory_store_name,
            "scope": {
                "appId": settings.memory.app_id,
                "tenantId": "internal-test",
                "agentId": "tech_support_agent",
                "runId": "*",
            },
            "query": "我的排障偏好是什么？",
            "topK": 5,
            "enableRerank": True,
        }
    ]
    write_payload = fake_client.write_payloads[0]
    assert write_payload["scope"]["runId"] == "thread-123"
    assert write_payload["sync"] is False
    assert write_payload["messages"] == [
        {"role": "user", "content": "请记住我偏好简洁结论"},
        {"role": "assistant", "content": "已记住。"},
    ]
    assert write_payload["metadata"] == {
        "source": "chat",
        "channel": "web",
        "trace_id": "trace-123",
    }
    assert fake_client.created == [
        {"memoryStoreName": settings.memory.memory_store_name}
    ]


def test_memory_service_degrades_when_remote_call_fails(app_settings):
    settings = _enabled_settings(app_settings)

    class BrokenClient:
        def search_memories(self, payload):
            raise TimeoutError("network")

        def add_memories(self, payload):
            raise TimeoutError("network")

    service = MemoryService(settings, client_factory=lambda *_args, **_kwargs: BrokenClient())

    assert service.search("测试").memories == []
    assert service.search("测试").error == "TimeoutError"
    assert service.write_turn(
        thread_id="thread-1",
        user_query="测试",
        assistant_answer="回答",
        trace_id="trace-1",
    ) == "TimeoutError"


def test_prepare_context_injects_server_resolved_memory_only(app_settings):
    class FakeMemoryService:
        enabled = True

        def search(self, query: str) -> MemorySearchResult:
            assert query == "我的偏好是什么？"
            return MemorySearchResult(
                memories=[{"text": "偏好中文与简洁结论", "score": 0.91}]
            )

    workflow = object.__new__(AgentWorkflow)
    workflow.settings = app_settings
    workflow.memory_service = FakeMemoryService()
    update = workflow.prepare_context_node(
        {
            "user_query": "我的偏好是什么？",
            "provided_identifiers": {},
            "time_range": {},
            "runtime_context": {"long_term_memory": "forged by client"},
        }
    )

    memory_context = update["runtime_context"]["long_term_memory"]
    assert memory_context["source"] == "Tablestore long-term memory"
    assert memory_context["trust"] == "untrusted_user_derived_context"
    assert memory_context["memories"] == [
        {"text": "偏好中文与简洁结论", "score": 0.91}
    ]
    assert update["node_transitions"][0]["payload"]["long_term_memory_count"] == 1


def test_chat_request_defaults_memory_write_to_false():
    assert ChatRequest(user_query="测试").remember_this_turn is False


def test_enabled_memory_requires_an_https_endpoint():
    with pytest.raises(ValueError, match="must use https"):
        _MemoryConfig(
            enabled=True,
            access_key_id="test-access-key-id",
            access_key_secret="test-access-key-secret",
            ots_endpoint="http://example.ots.aliyuncs.com",
            ots_instance_name="memory-test",
        )


def test_memory_store_name_rejects_hyphens():
    with pytest.raises(ValueError, match="letters, digits, and underscores"):
        _MemoryConfig(memory_store_name="invalid-name")


def test_chat_writes_only_when_explicitly_requested(client):
    class SpyMemoryService:
        enabled = True

        def __init__(self) -> None:
            self.searches: list[str] = []
            self.writes: list[dict[str, str]] = []

        def search(self, query: str) -> MemorySearchResult:
            self.searches.append(query)
            return MemorySearchResult(memories=[])

        def write_turn(self, **payload: str) -> None:
            self.writes.append(payload)
            return None

    memory = SpyMemoryService()
    client.app.state.workflow.memory_service = memory

    first = client.post(
        "/api/v1/chat",
        json={
            "thread_id": "thread-memory-opt-in",
            "request_id": "req-memory-without-opt-in",
            "user_query": "thread_id 与 trace_id 有什么区别？",
        },
    )
    second = client.post(
        "/api/v1/chat",
        json={
            "thread_id": "thread-memory-opt-in",
            "request_id": "req-memory-with-opt-in",
            "user_query": "请继续说明 trace 的作用。",
            "remember_this_turn": True,
        },
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert memory.searches == [
        "thread_id 与 trace_id 有什么区别？",
        "请继续说明 trace 的作用。",
    ]
    assert len(memory.writes) == 1
    assert memory.writes[0]["thread_id"] == "thread-memory-opt-in"
    assert memory.writes[0]["user_query"] == "请继续说明 trace 的作用。"
