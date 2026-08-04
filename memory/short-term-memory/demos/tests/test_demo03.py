from langgraph.checkpoint.memory import InMemorySaver

from short_memory_demos.demo03_postgres_checkpoint.flow import (
    PostgresCheckpointChat,
)


class FakeLLM:
    def reply(self, messages):
        return " > ".join(item["content"] for item in messages)


def test_application_can_be_imported():
    from short_memory_demos.demo03_postgres_checkpoint.app import app

    assert app.title == "Demo 03 | 重启后还能接上话的客服"


def test_new_application_instance_recovers_same_thread():
    checkpointer = InMemorySaver()
    first_process = PostgresCheckpointChat(FakeLLM(), checkpointer)
    first_process.chat(
        user_id="user-a",
        session_id="shipping",
        message="为什么我的订单还不发货？",
    )

    second_process = PostgresCheckpointChat(FakeLLM(), checkpointer)
    result = second_process.chat(
        user_id="user-a",
        session_id="shipping",
        message="20260001",
    )

    assert [item["content"] for item in result["messages"]] == [
        "为什么我的订单还不发货？",
        "为什么我的订单还不发货？",
        "20260001",
        "为什么我的订单还不发货？ > 为什么我的订单还不发货？ > 20260001",
    ]
