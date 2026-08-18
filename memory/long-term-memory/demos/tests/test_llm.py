from long_term_memory_demo.llm import _parse_candidates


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


def test_candidate_parser_accepts_single_character_size():
    result = _parse_candidates(
        '{"memories":[{"memory_key":"preference.clothing.size",'
        '"action":"UPSERT","text":"L"}]}'
    )

    assert len(result) == 1
    assert result[0].text == "L"
