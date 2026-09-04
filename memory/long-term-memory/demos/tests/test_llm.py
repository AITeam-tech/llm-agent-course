from types import SimpleNamespace

from long_term_memory_demo.llm import (
    QwenAgentModel,
    _memory_context,
    _memory_write_context,
    _finalize_answer,
    _parse_candidates,
)
from long_term_memory_demo.models import MemoryMutation, MemoryRecord


def test_candidate_parser_accepts_preferences_and_delete_actions():
    result = _parse_candidates(
        """```json
        {"memories":[
          {"memory_key":"preference.clothing.color","action":"UPSERT","text":"用户喜欢黑色衣服","liked_items":["黑色"],"disliked_items":[]},
          {"memory_key":"preference.delivery.method","action":"DELETE","text":""}
        ]}
        ```"""
    )

    assert [(item.memory_key, item.action) for item in result] == [
        ("preference.clothing.color", "UPSERT"),
        ("preference.delivery.method", "DELETE"),
    ]


def test_candidate_parser_rejects_transaction_facts():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.clothing.color",'
        '"action":"UPSERT","text":"订单已经退款成功",'
        '"liked_items":["黑色"],"disliked_items":[]}]}'
    )

    assert result == []


def test_candidate_parser_accepts_allowed_salutation_key():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.user.salutation",'
        '"action":"UPSERT","text":"以后请称呼我为王先生"}]}'
    )

    assert len(result) == 1
    assert result[0].memory_key == "preference.user.salutation"


def test_candidate_parser_rejects_key_outside_fixed_schema():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.food.fruit",'
        '"action":"UPSERT","text":"用户喜欢水果"}]}'
    )

    assert result == []


def test_candidate_parser_accepts_single_character_size():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.clothing.top.size",'
        '"action":"UPSERT","text":"L"}]}'
    )

    assert len(result) == 1
    assert result[0].text == "L"


def test_candidate_extraction_retries_empty_result_without_keyword_rules():
    responses = iter(
        [
            SimpleNamespace(content='{"memories":[]}'),
            SimpleNamespace(
                content=(
                    '{"memories":[{"memory_key":"preference.food.category",'
                    '"action":"UPSERT","text":"用户爱吃蔬菜",'
                    '"liked_items":["蔬菜"],"disliked_items":[]}]}'
                )
            ),
        ]
    )
    model = QwenAgentModel.__new__(QwenAgentModel)
    model._model = SimpleNamespace(invoke=lambda messages: next(responses))

    result = model.extract_candidates("我爱吃菜")

    assert len(result) == 1
    assert result[0].memory_key == "preference.food.category"
    assert result[0].liked_items == ("蔬菜",)


def test_candidate_parser_accepts_mixed_food_preferences():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.food.category",'
        '"action":"UPSERT","text":"用户喜欢螺蛳粉但不喜欢西瓜",'
        '"liked_items":["螺蛳粉"],"disliked_items":["西瓜"]}]}'
    )

    assert result[0].liked_items == ("螺蛳粉",)
    assert result[0].disliked_items == ("西瓜",)


def test_candidate_parser_rejects_food_without_structured_items():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.food.category",'
        '"action":"UPSERT","text":"用户喜欢西瓜"}]}'
    )

    assert result == []


def test_candidate_parser_rejects_deprecated_generic_size_key():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.clothing.size",'
        '"action":"UPSERT","text":"L"}]}'
    )

    assert result == []


def test_business_query_is_selected_from_model_tool_call():
    class ToolCallingModel:
        def bind_tools(self, tools):
            self.tools = tools
            return self

        def invoke(self, messages):
            return SimpleNamespace(
                tool_calls=[
                    {
                        "name": "query_order_system",
                        "args": {"query": "昨天买的鞋怎么还不发货"},
                    }
                ]
            )

    model = QwenAgentModel.__new__(QwenAgentModel)
    model._model = ToolCallingModel()

    assert (
        model.select_business_query("昨天买的鞋怎么还不发货")
        == "昨天买的鞋怎么还不发货"
    )


def test_business_query_skips_tool_when_model_returns_no_call():
    class NoToolCallModel:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            return SimpleNamespace(tool_calls=[])

    model = QwenAgentModel.__new__(QwenAgentModel)
    model._model = NoToolCallModel()

    assert model.select_business_query("我喜欢蓝色") is None


def test_memory_context_uses_observation_evidence():
    context = _memory_context(
        [
            MemoryRecord(
                id="mem-1",
                text="用户的服装尺码偏好是 L 码",
                memory_key="preference.clothing.top.size",
                observed_at="2026-08-18T12:00:00+00:00",
                source_thread_id="session-a",
            )
        ]
    )

    assert "用户表达时间=2026年08月18日 20:00:00（北京时间）" in context
    assert "来源会话=session-a" in context


def test_memory_context_does_not_treat_created_at_as_observation_time():
    context = _memory_context(
        [
            MemoryRecord(
                id="mem-1",
                text="用户的服装尺码偏好是 L 码",
                memory_key="preference.clothing.top.size",
                created_at="2026-08-18T12:00:00+00:00",
            )
        ]
    )

    assert "记忆首次保存时间=2026年08月18日 20:00:00（北京时间）" in context
    assert "不等于原始表达时间" in context


def test_memory_write_context_only_confirms_real_mutations():
    assert "成功" in _memory_write_context(
        "written",
        [MemoryMutation("mem-1", "preference.sports.activity", "ADD")],
    )
    assert "没有确认保存" in _memory_write_context("write_degraded", [])
    assert "没有可保存" in _memory_write_context("no_change", [])


def test_final_answer_removes_unverified_memory_claim():
    assert "已记录" not in _finalize_answer(
        "已记录您喜欢打羽毛球。", "no_change", []
    )
    assert "没有生成可保存" in _finalize_answer(
        "已记录您喜欢打羽毛球。", "no_change", []
    )


def test_final_answer_confirms_actual_memory_write():
    answer = _finalize_answer(
        "羽毛球是一项很好的运动。",
        "written",
        [MemoryMutation("mem-1", "preference.sport.activity", "ADD")],
    )

    assert "已记录到长期记忆" in answer
