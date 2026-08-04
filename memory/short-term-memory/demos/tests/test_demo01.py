from short_memory_demos.demo01_stateless_chat.flow import chat_without_memory


class FakeLLM:
    def reply(self, messages):
        return " > ".join(item["content"] for item in messages)


def test_application_can_be_imported():
    from short_memory_demos.demo01_stateless_chat.app import app

    assert app.title == "Demo 01 | 没有记忆的客服"


def test_each_request_only_sends_the_current_message():
    llm = FakeLLM()

    chat_without_memory(llm, "为什么我的订单还不发货？")
    result = chat_without_memory(llm, "20260001")

    assert result["answer"] == "20260001"
    assert [item["content"] for item in result["messages"]] == ["20260001"]
