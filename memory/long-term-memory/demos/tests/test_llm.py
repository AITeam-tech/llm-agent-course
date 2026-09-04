from long_term_memory_demo.llm import _memory_context, _parse_candidates
from long_term_memory_demo.models import MemoryRecord


def test_candidate_parser_accepts_preferences_and_delete_actions():
    result = _parse_candidates(
        """```json
        {"memories":[
          {"memory_key":"preference.clothing.color","action":"UPSERT","text":"用户喜欢黑色衣服"},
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
        '"action":"UPSERT","text":"订单已经退款成功"}]}'
    )

    assert result == []


def test_candidate_parser_accepts_custom_stable_preference_key():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.user.salutation",'
        '"action":"UPSERT","text":"以后请称呼我为王先生"}]}'
    )

    assert len(result) == 1
    assert result[0].memory_key == "preference.user.salutation"


def test_candidate_parser_accepts_single_character_size():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.clothing.size",'
        '"action":"UPSERT","text":"L"}]}'
    )

    assert len(result) == 1
    assert result[0].text == "L"


def test_memory_context_uses_observation_evidence():
    context = _memory_context(
        [
            MemoryRecord(
                id="mem-1",
                text="用户的服装尺码偏好是 L 码",
                memory_key="preference.clothing.size",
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
                memory_key="preference.clothing.size",
                created_at="2026-08-18T12:00:00+00:00",
            )
        ]
    )

    assert "记忆首次保存时间=2026年08月18日 20:00:00（北京时间）" in context
    assert "不等于原始表达时间" in context
