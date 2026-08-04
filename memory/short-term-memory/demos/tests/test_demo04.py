from langgraph.checkpoint.memory import InMemorySaver

from short_memory_demos.demo03_postgres_checkpoint.flow import PostgresCheckpointChat
from short_memory_demos.demo04_context_compression.flow import (
    ContextCompressionChat,
)


class FakeLLM:
    def reply(self, messages):
        return "模型看到：" + " > ".join(item["content"] for item in messages)

    def summarize(self, messages, previous_summary):
        prefix = f"{previous_summary}；" if previous_summary else ""
        return prefix + "早期对话包含订单号 20260001 和发货问题"


def test_application_can_be_imported():
    from short_memory_demos.demo04_context_compression.app import app

    assert app.title == "Demo 04 | 对话很长也不用全部发送"


def test_compression_keeps_raw_messages_and_sends_summary_with_recent_window():
    conversation = ContextCompressionChat(FakeLLM(), InMemorySaver())
    seeded = conversation.seed(user_id="user-a", session_id="shipping")

    assert seeded["summary"] == ""
    assert len(seeded["raw_messages"]) == 12

    result = conversation.chat(
        user_id="user-a",
        session_id="shipping",
        message="我刚才提供的订单号是什么？",
    )

    assert result["compressed"] is True
    assert len(result["raw_messages"]) == 14
    assert result["model_context"][0] == {
        "role": "summary",
        "content": "早期对话包含订单号 20260001 和发货问题",
    }
    assert [item["content"] for item in result["model_context"][1:]] == [
        "好的，送达前需要提前联系。",
        "我刚才提供的订单号是什么？",
    ]
    assert result["metrics"]["context_messages"] == 3
    assert result["metrics"]["raw_messages"] == 13
    assert result["metrics"]["context_tokens"] < result["metrics"]["raw_tokens"]
    assert result["metrics"]["reduction_percent"] > 0


def test_short_conversation_does_not_trigger_summary():
    conversation = ContextCompressionChat(FakeLLM(), InMemorySaver())

    result = conversation.chat(
        user_id="user-a",
        session_id="short",
        message="为什么我的订单还不发货？",
    )

    assert result["compressed"] is False
    assert result["summary"] == ""
    assert result["model_context"] == [
        {"role": "user", "content": "为什么我的订单还不发货？"}
    ]


def test_existing_summary_counts_toward_compression_threshold():
    checkpointer = InMemorySaver()
    conversation = ContextCompressionChat(FakeLLM(), checkpointer)
    conversation.graph.invoke(
        {
            "messages": [
                {"role": "user", "content": "消息 A"},
                {"role": "assistant", "content": "消息 B"},
            ],
            "raw_messages": [
                {"role": "user", "content": "消息 A"},
                {"role": "assistant", "content": "消息 B"},
            ],
            "summary": "这是一段已经存在的较早对话摘要。" * 20,
        },
        config={
            "configurable": {
                "thread_id": "user-a:long-summary",
                "action": "seed",
            }
        },
    )

    result = conversation.chat(
        user_id="user-a",
        session_id="long-summary",
        message="继续",
    )

    assert result["compressed"] is True
    assert result["summary"].startswith("这是一段已经存在的较早对话摘要。")


def test_threads_are_isolated_and_reset_only_clears_target_thread():
    conversation = ContextCompressionChat(FakeLLM(), InMemorySaver())
    conversation.seed(user_id="user-a", session_id="same")
    conversation.seed(user_id="user-b", session_id="same")

    conversation.reset(user_id="user-a", session_id="same")
    result = conversation.chat(
        user_id="user-b",
        session_id="same",
        message="继续",
    )

    assert result["compressed"] is True
    assert result["raw_messages"][0]["content"] == "为什么我的订单还不发货？"


def test_demo04_upgrades_and_compresses_demo03_checkpoint():
    checkpointer = InMemorySaver()
    demo03 = PostgresCheckpointChat(FakeLLM(), checkpointer)
    demo03.chat(
        user_id="user-a",
        session_id="shipping",
        message="为什么我的订单还不发货？",
    )

    demo04 = ContextCompressionChat(FakeLLM(), checkpointer)
    result = demo04.chat(
        user_id="user-a",
        session_id="shipping",
        message="订单号是 20260001。",
    )

    assert [item["content"] for item in result["raw_messages"][:3]] == [
        "为什么我的订单还不发货？",
        "模型看到：为什么我的订单还不发货？",
        "订单号是 20260001。",
    ]


def test_new_demo04_instance_recovers_summary_and_raw_messages():
    checkpointer = InMemorySaver()
    first_process = ContextCompressionChat(FakeLLM(), checkpointer)
    first_process.seed(user_id="user-a", session_id="shipping")
    first_process.chat(
        user_id="user-a",
        session_id="shipping",
        message="我刚才提供的订单号是什么？",
    )

    second_process = ContextCompressionChat(FakeLLM(), checkpointer)
    result = second_process.chat(
        user_id="user-a",
        session_id="shipping",
        message="送货有什么限制？",
    )

    assert result["summary"].startswith("早期对话包含订单号 20260001")
    assert len(result["raw_messages"]) == 16
