from types import SimpleNamespace

from ecommerce_function_calling.agent import run_agent


class FakeCompletions:
    def __init__(self) -> None:
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            tool_call = SimpleNamespace(
                id="call_test_01",
                function=SimpleNamespace(
                    name="query_order",
                    arguments='{"ordered_date":"2026-07-25"}',
                ),
            )
            message = SimpleNamespace(content=None, tool_calls=[tool_call])
        else:
            tool_message = kwargs["messages"][-1]
            assert tool_message["role"] == "tool"
            assert tool_message["tool_call_id"] == "call_test_01"
            assert "O20260725001" in tool_message["content"]
            message = SimpleNamespace(
                content="查到了，耳机订单仍在待发货状态。",
                tool_calls=None,
            )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
        )


def test_agent_completes_tool_call_loop() -> None:
    completions = FakeCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    reply = run_agent(
        "为什么我昨天买的东西还没发货？",
        customer_id="C001",
        client=client,
        model="fake-model",
    )

    assert reply == "查到了，耳机订单仍在待发货状态。"
    assert completions.calls == 2
