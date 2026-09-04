from langgraph.checkpoint.memory import InMemorySaver

from long_term_memory_demo.graph import LongTermMemoryChat
from tests.helpers import FakeAgentModel, FakeMemoryBackend


def _chat(memory: FakeMemoryBackend) -> LongTermMemoryChat:
    return LongTermMemoryChat(
        model=FakeAgentModel(),
        memory=memory,
        checkpointer=InMemorySaver(),
    )


def test_new_thread_recalls_same_users_memory_and_isolates_other_users():
    memory = FakeMemoryBackend()
    conversation = _chat(memory)
    conversation.chat(
        user_id="user-1",
        thread_id="session-a",
        message="我喜欢黑色衣服",
    )

    recalled = conversation.chat(
        user_id="user-1",
        thread_id="session-b",
        message="帮我推荐衣服",
    )
    isolated = conversation.chat(
        user_id="user-2",
        thread_id="session-b",
        message="帮我推荐衣服",
    )

    assert [item.text for item in recalled["recalled_memories"]] == ["用户喜欢黑色衣服"]
    assert isolated["recalled_memories"] == []


def test_memory_write_records_observation_thread_and_time():
    memory = FakeMemoryBackend()
    conversation = _chat(memory)

    conversation.chat(
        user_id="user-1",
        thread_id="session-a",
        message="我喜欢黑色衣服",
    )

    record = memory.list(user_id="user-1")[0]
    assert record.source_thread_id == "session-a"
    assert record.observed_at is not None


def test_conflict_updates_same_memory_key():
    memory = FakeMemoryBackend()
    conversation = _chat(memory)
    conversation.chat(user_id="user-1", thread_id="a", message="我平时穿 L 码")
    first_id = memory.list(user_id="user-1", memory_key="preference.clothing.top.size")[
        0
    ].id

    result = conversation.chat(
        user_id="user-1", thread_id="b", message="我现在改穿 M 码"
    )
    records = memory.list(user_id="user-1", memory_key="preference.clothing.top.size")

    assert len(records) == 1
    assert records[0].id == first_id
    assert records[0].text == "用户常穿 M 码"
    assert result["memory_events"][0].event == "UPDATE"


def test_repeated_preference_is_reported_as_no_change():
    memory = FakeMemoryBackend()
    conversation = _chat(memory)
    conversation.chat(user_id="user-1", thread_id="a", message="我平时穿 L 码")

    result = conversation.chat(
        user_id="user-1", thread_id="b", message="我还是穿 L 码"
    )

    assert result["memory_status"] == "no_change"


def test_natural_language_delete_removes_delivery_preference():
    memory = FakeMemoryBackend()
    conversation = _chat(memory)
    conversation.chat(user_id="user-1", thread_id="a", message="我偏好菜鸟驿站取件")

    result = conversation.chat(
        user_id="user-1", thread_id="b", message="删除我的配送偏好"
    )

    assert memory.list(user_id="user-1") == []
    assert result["memory_events"][0].event == "DELETE"


def test_transaction_query_uses_business_tool_and_is_not_memorized():
    memory = FakeMemoryBackend()
    result = _chat(memory).chat(
        user_id="customer-1001",
        thread_id="order",
        message="订单 ORD-2026-002 已经退款了吗？",
    )

    assert "退款审核中" in result["answer"]
    assert result["recalled_memories"] == []
    assert memory.list(user_id="customer-1001") == []


def test_transaction_query_finds_yesterdays_shoes_without_order_id():
    memory = FakeMemoryBackend()
    result = _chat(memory).chat(
        user_id="customer-1001",
        thread_id="order",
        message="昨天买的鞋怎么还不发货？",
    )

    assert "ORD-2026-003" in result["answer"]
    assert "商家尚未发货" in result["answer"]
    assert result["recalled_memories"] == []
    assert memory.list(user_id="customer-1001") == []


def test_memory_failures_are_reported_as_degraded_without_losing_answer():
    memory = FakeMemoryBackend()
    memory.fail_search = True
    conversation = _chat(memory)

    result = conversation.chat(user_id="user-1", thread_id="a", message="帮我推荐衣服")

    assert result["answer"] == "已收到"
    assert result["memory_status"] == "read_degraded"


def test_memory_write_failures_are_reported_as_degraded_without_losing_answer():
    memory = FakeMemoryBackend()
    memory.fail_write = True

    result = _chat(memory).chat(
        user_id="user-1", thread_id="a", message="我喜欢黑色衣服"
    )

    assert result["answer"] == "已收到"
    assert result["memory_status"] == "write_degraded"
    assert result["memory_events"] == []
