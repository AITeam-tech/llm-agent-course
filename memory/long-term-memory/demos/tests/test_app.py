from contextlib import contextmanager

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from long_term_memory_demo.app import AppServices, create_app
from long_term_memory_demo.graph import LongTermMemoryChat
from tests.helpers import FakeAgentModel, FakeMemoryBackend


def _client():
    memory = FakeMemoryBackend()
    services = AppServices(
        conversation=LongTermMemoryChat(
            model=FakeAgentModel(),
            memory=memory,
            checkpointer=InMemorySaver(),
        ),
        memory=memory,
    )

    @contextmanager
    def factory():
        yield services

    return TestClient(create_app(factory)), memory


def test_chat_list_and_delete_memory():
    client, memory = _client()
    with client:
        response = client.post(
            "/api/chat",
            json={
                "user_id": "user-1",
                "thread_id": "session-a",
                "message": "我喜欢黑色衣服",
            },
        )
        assert response.status_code == 200
        assert response.json()["memory_status"] == "written"

        listed = client.get("/api/memories", params={"user_id": "user-1"})
        assert listed.status_code == 200
        memory_id = listed.json()["memories"][0]["id"]

        deleted = client.delete(
            f"/api/memories/{memory_id}", params={"user_id": "user-1"}
        )
        assert deleted.status_code == 200
        assert memory.list(user_id="user-1") == []


def test_health_and_static_page():
    client, _ = _client()
    with client:
        health = client.get("/api/health")
        page = client.get("/")

    assert health.json()["elasticsearch_version"] == "8.17.0"
    assert page.status_code == 200
    assert "电商客服长期记忆" in page.text


def test_delete_checks_memory_owner():
    client, _ = _client()
    with client:
        created = client.post(
            "/api/chat",
            json={
                "user_id": "user-1",
                "thread_id": "session-a",
                "message": "我喜欢黑色衣服",
            },
        ).json()
        memory_id = created["memory_events"][0]["id"]
        response = client.delete(
            f"/api/memories/{memory_id}", params={"user_id": "user-2"}
        )

    assert response.status_code == 403
