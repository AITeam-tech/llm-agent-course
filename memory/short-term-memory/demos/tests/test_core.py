from short_memory_demos.compression import SUMMARY_PREFIX, compress_messages
from short_memory_demos.llm import QwenClient
from short_memory_demos.memory_flow import (
    MemoryConversation,
    run_stateless_conversation,
)


class FakeLLM:
    def reply(self, messages):
        return " > ".join(item["content"] for item in messages)

    def summarize(self, messages, previous_summary):
        contents = [item["content"] for item in messages]
        return " | ".join(filter(None, [previous_summary, *contents]))


def test_application_can_be_imported():
    from short_memory_demos.app import app

    assert app.title == "Agent 短期记忆 Demo"


def test_demo01_only_sends_the_current_message():
    llm = FakeLLM()

    run_stateless_conversation(llm, "为什么我的订单还不发货？")
    result = run_stateless_conversation(llm, "20260001")

    assert result["answer"] == "20260001"
    assert [item["content"] for item in result["messages"]] == ["20260001"]


def test_local_fallback_exposes_the_difference_between_demo01_and_demo02():
    without_history = QwenClient._fallback(
        [{"role": "user", "content": "20260001"}]
    )
    with_history = QwenClient._fallback(
        [
            {"role": "user", "content": "为什么我的订单还不发货？"},
            {"role": "assistant", "content": "请提供订单号。"},
            {"role": "user", "content": "20260001"},
        ]
    )

    assert "请说明" in without_history
    assert "我记得你在询问发货问题" in with_history


def test_demo02_restores_messages_from_the_same_thread():
    conversation = MemoryConversation(FakeLLM())

    conversation.chat(
        user_id="user-a",
        session_id="shipping",
        message="为什么我的订单还不发货？",
    )
    result = conversation.chat(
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


def test_demo02_isolates_messages_by_user_and_session():
    conversation = MemoryConversation(FakeLLM())
    conversation.chat(user_id="user-a", session_id="same", message="消息 A")

    result = conversation.chat(user_id="user-b", session_id="same", message="消息 B")

    assert [item["content"] for item in result["messages"]] == ["消息 B", "消息 B"]


def test_compression_summarizes_older_messages_and_keeps_recent_messages():
    messages = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"m{index}"}
        for index in range(6)
    ]

    compressed = compress_messages(FakeLLM(), messages, trigger=6, keep=2)

    assert compressed[0]["content"] == f"{SUMMARY_PREFIX}m0 | m1 | m2 | m3"
    assert compressed[1:] == messages[-2:]


def test_compression_updates_existing_summary():
    messages = [
        {"role": "system", "content": f"{SUMMARY_PREFIX}旧摘要"},
        *[
            {"role": "user" if index % 2 == 0 else "assistant", "content": f"m{index}"}
            for index in range(6)
        ],
    ]

    compressed = compress_messages(FakeLLM(), messages, trigger=6, keep=2)

    assert compressed[0]["content"].startswith(f"{SUMMARY_PREFIX}旧摘要 | m0")
    assert compressed[1:] == messages[-2:]
