from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver

from short_memory_demos.demo03_postgres_checkpoint.flow import PostgresCheckpointChat
from short_memory_demos.demo04_context_compression.flow import ContextCompressionChat


class FakeChatModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "test-chat-model"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop=None,
        run_manager=None,
        **kwargs,
    ) -> ChatResult:
        contents = [str(message.content) for message in messages]
        if any("请输出更新后的会话摘要" in content for content in contents):
            answer = "用户咨询订单 20260001，要求避开周末送货并在工作日送达前联系。"
        else:
            answer = "模型看到：" + " > ".join(contents)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=answer))])


class Demo03FakeLLM:
    def reply(self, messages):
        return "已记录。"


def build_demo03_history(
    checkpointer: InMemorySaver,
    thread: str = "shipping",
) -> None:
    demo03 = PostgresCheckpointChat(Demo03FakeLLM(), checkpointer)
    for message in [
        "为什么我的订单还不发货？",
        "订单号是 20260001。",
        "周末家里没人，请不要周末送货。",
    ]:
        demo03.chat(user_id="user-a", session_id=thread, message=message)


def test_application_can_be_imported():
    from short_memory_demos.demo04_context_compression.app import app

    assert app.title == "Demo 04 | 对话很长也不用全部发送"


def test_summarization_middleware_replaces_old_messages():
    checkpointer = InMemorySaver()
    build_demo03_history(checkpointer)
    conversation = ContextCompressionChat(FakeChatModel(), checkpointer)

    result = conversation.chat(
        user_id="user-a",
        session_id="shipping",
        message="我刚才提供的订单号是什么？",
    )

    assert result["compressed"] is True
    assert result["messages"][0]["role"] == "summary"
    assert "订单 20260001" in result["messages"][0]["content"]
    assert len(result["messages"]) < 8
    assert not any(
        item["content"] == "为什么我的订单还不发货？"
        for item in result["messages"]
    )


def test_short_conversation_does_not_trigger_summary():
    conversation = ContextCompressionChat(FakeChatModel(), InMemorySaver())

    result = conversation.chat(
        user_id="user-a",
        session_id="short",
        message="为什么我的订单还不发货？",
    )

    assert result["compressed"] is False
    assert [item["role"] for item in result["messages"]] == ["user", "assistant"]


def test_demo04_recovers_demo03_checkpoint_with_same_thread_id():
    checkpointer = InMemorySaver()
    build_demo03_history(checkpointer)

    demo04 = ContextCompressionChat(FakeChatModel(), checkpointer)
    result = demo04.chat(
        user_id="user-a",
        session_id="shipping",
        message="订单号是 20260001。",
    )

    assert result["messages"][0]["role"] == "summary"
    assert "订单 20260001" in result["messages"][0]["content"]


def test_new_instance_recovers_summarized_checkpoint():
    checkpointer = InMemorySaver()
    build_demo03_history(checkpointer)
    first_process = ContextCompressionChat(FakeChatModel(), checkpointer)
    first_process.chat(
        user_id="user-a",
        session_id="shipping",
        message="我刚才提供的订单号是什么？",
    )

    second_process = ContextCompressionChat(FakeChatModel(), checkpointer)
    result = second_process.chat(
        user_id="user-a",
        session_id="shipping",
        message="送货有什么限制？",
    )

    assert result["messages"][0]["role"] == "summary"


def test_history_reads_latest_checkpoint_without_invoking_model():
    checkpointer = InMemorySaver()
    conversation = ContextCompressionChat(FakeChatModel(), checkpointer)
    conversation.chat(user_id="user-a", session_id="shipping", message="第一条")

    result = conversation.history(user_id="user-a", session_id="shipping")

    assert [item["content"] for item in result["messages"]]
    assert conversation.history(user_id="user-a", session_id="missing")["messages"] == []


def test_threads_are_isolated_and_reset_only_clears_target_thread():
    checkpointer = InMemorySaver()
    build_demo03_history(checkpointer, thread="same")
    demo03 = PostgresCheckpointChat(Demo03FakeLLM(), checkpointer)
    demo03.chat(user_id="user-b", session_id="same", message="另一个用户的消息")
    conversation = ContextCompressionChat(FakeChatModel(), checkpointer)

    conversation.reset(user_id="user-a", session_id="same")
    result = conversation.chat(
        user_id="user-b",
        session_id="same",
        message="继续",
    )

    assert result["compressed"] is False
    assert result["messages"][0]["content"] == "另一个用户的消息"
