from short_memory_demos.compression import SUMMARY_PREFIX, compress_messages
from short_memory_demos.core import MemorySessionStore


class FakeLLM:
    def summarize(self, messages, previous_summary):
        contents = [item["content"] for item in messages]
        return " | ".join(filter(None, [previous_summary, *contents]))


def test_memory_sessions_are_isolated_by_user_and_session():
    store = MemorySessionStore()
    store.append("user-a", "same", [{"role": "user", "content": "消息 A"}])

    assert store.get("user-a", "same").messages[0]["content"] == "消息 A"
    assert store.get("user-b", "same").messages == []


def test_clear_removes_conversation_messages():
    store = MemorySessionStore()
    store.append("user-a", "shipping", [{"role": "user", "content": "你好"}])
    store.clear("user-a", "shipping")

    assert store.get("user-a", "shipping").messages == []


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
