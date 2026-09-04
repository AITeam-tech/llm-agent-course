"""回答生成与长期记忆候选提取使用的 Qwen 模型适配层。"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from .config import Settings
from .memory_keys import (
    ACTIVE_MEMORY_KEYS,
    COLLECTION_MEMORY_KEYS,
    MEMORY_KEY_DESCRIPTIONS,
)
from .models import MemoryCandidate, MemoryMutation, MemoryRecord, MemoryStatus

_MEMORY_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*)+$")

_TRANSACTION_FACT = re.compile(
    r"(订单|退款|支付|物流|库存).{0,20}(状态|已经|已|未|成功|失败|完成|发货|到货)"
)
_UNVERIFIED_MEMORY_CLAIM = re.compile(
    r"(?:好的[，,！!]?)?(?:我)?已(?:为您)?(?:记录|记住|保存)[^。！？\n]*[。！？]?"
)


@tool
def query_order_system(query: str) -> str:
    """查询当前用户的订单、支付、退款、库存、发货或物流实时信息。

    query 应保留用户提供的订单号、时间、商品名称等限定条件。只有用户确实在
    查询实时业务信息时才调用；用户偏好和普通聊天不要调用。
    """

    return query


class AgentModel(Protocol):
    """图编排层所需的模型能力，测试可用确定性 Fake 实现替换。"""

    def reply(
        self,
        messages: Sequence[BaseMessage],
        memories: Sequence[MemoryRecord],
        business_result: str | None,
        memory_status: MemoryStatus,
        memory_events: Sequence[MemoryMutation],
    ) -> str: ...

    def extract_candidates(self, user_message: str) -> list[MemoryCandidate]: ...

    def select_business_query(self, user_message: str) -> str | None: ...


class QwenAgentModel:
    """复用一个 OpenAI-compatible Qwen client 完成回答和候选提取。"""

    def __init__(self, settings: Settings) -> None:
        self._model = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model_id,
            temperature=0,
            timeout=settings.llm_request_timeout,
        )

    def select_business_query(self, user_message: str) -> str | None:
        """通过模型 Function Calling 判断是否查询实时业务系统。"""

        model_with_tools = self._model.bind_tools([query_order_system])
        response = model_with_tools.invoke(
            [
                SystemMessage(
                    content=(
                        "判断用户请求是否需要查询实时交易数据。需要时调用工具，"
                        "并在 query 中保留原始订单号、时间和商品条件；否则直接回答无需工具。"
                    )
                ),
                HumanMessage(content=user_message),
            ]
        )
        for call in response.tool_calls:
            if call.get("name") != query_order_system.name:
                continue
            query = str(call.get("args", {}).get("query", "")).strip()
            return query or user_message
        return None

    def reply(
        self,
        messages: Sequence[BaseMessage],
        memories: Sequence[MemoryRecord],
        business_result: str | None,
        memory_status: MemoryStatus,
        memory_events: Sequence[MemoryMutation],
    ) -> str:
        """生成客服回答，并在 SystemMessage 中明确不同事实来源的权限。"""

        memory_context = _memory_context(memories)
        business_context = business_result or "未调用业务系统"
        write_context = _memory_write_context(memory_status, memory_events)
        # Prompt 将长期偏好和实时业务结果分区展示。模型可以用偏好做个性化，
        # 但订单/支付/物流等事实只能引用业务工具结果，不能从记忆或对话猜测。
        system = SystemMessage(
            content=(
                "你是电商客服。回答要简洁、准确。长期记忆只能用于理解用户偏好，"
                "不能作为订单、支付、库存、物流或退款状态的事实来源。涉及交易状态时，"
                "只能依据下方业务系统结果；没有结果时必须说明无法确认。"
                "当用户询问何时表达过某项偏好时，只能依据记忆证据中的‘用户表达时间’；"
                "如果只有‘记忆首次保存时间’，必须明确它不等于原始表达时间，禁止根据"
                "消息顺序猜测‘上一条消息’或编造时间。只有本轮记忆处理结果明确显示保存成功，"
                "才能告诉用户‘已记录’；没有保存或写入失败时禁止声称已经记录。\n\n"
                f"长期记忆：\n{memory_context}\n\n"
                f"业务系统结果：\n{business_context}\n\n"
                f"本轮记忆处理结果：\n{write_context}"
            )
        )
        # 限制短期消息窗口，避免一个超长 thread 让 Prompt 无限增长；完整历史仍由
        # PostgresSaver 保存，需要时可以采用摘要等更精细的压缩策略。
        response = self._model.invoke([system, *list(messages)[-20:]])
        return _finalize_answer(
            _message_text(response.content), memory_status, memory_events
        )

    def extract_candidates(self, user_message: str) -> list[MemoryCandidate]:
        """从本轮用户表达中提取并校验长期记忆候选。"""

        # 这是“生成候选”而不是直接写库。模型输出随后还会经过 JSON 解析、
        # memory_key 白名单、action、文本长度和交易事实正则等确定性校验。
        allowed = "\n".join(
            f"- {key}: {description}"
            for key, description in MEMORY_KEY_DESCRIPTIONS.items()
        )
        prompt = (
            "从用户本轮表达中提取可跨会话复用的稳定用户信息或偏好。memory_key 必须且只能从"
            "下面的固定列表选择，禁止创建新 key。无法归入列表的信息不要保存。\n"
            f"{allowed}\n\n"
            "禁止保存订单、支付、退款、物流、库存状态或模型推测。用户明确说‘我喜欢’、"
            "‘我偏好’、‘我的爱好’、‘请叫我’等稳定信息时，只要属于上述固定类别就必须提取。"
            "preference.price.range 只表示跨商品类别的总体预算，单个品类或单次购物预算不要写入。"
            "用户明确要求删除某项偏好时，action 返回 DELETE；"
            "新增或更正偏好时 action 返回 UPSERT。text 使用包含偏好类别的完整句子，"
            "例如‘用户的服装尺码偏好是 L 码’，不能只返回‘L’。没有候选时返回空数组。"
            "描述中注明‘可同时保存多项’的 key 是多值集合：UPSERT 时必须额外返回 liked_items 和 "
            "disliked_items，两个数组只放本轮明确提到的项目；text 可概括本轮表达。"
            "例如‘我爱吃菜’应提取为："
            '{"memory_key":"preference.food.category","action":"UPSERT","text":"用户爱吃蔬菜",'
            '"liked_items":["蔬菜"],"disliked_items":[]}。'
            "只返回 JSON，格式为："
            '{"memories":[{"memory_key":"...","action":"UPSERT|DELETE",'
            '"text":"UPSERT 时填写用户偏好，DELETE 时为空",'
            '"liked_items":["仅多值集合 key 使用"],'
            '"disliked_items":["仅多值集合 key 使用"]}]}。\n\n'
            f"用户消息：{user_message}"
        )
        response = self._model.invoke(
            [
                SystemMessage(content="你是长期记忆候选提取器，只输出合法 JSON。"),
                HumanMessage(content=prompt),
            ]
        )
        candidates = _parse_candidates(_message_text(response.content))
        if candidates:
            return candidates
        retry = self._model.invoke(
            [
                SystemMessage(content="你是长期记忆候选提取器，只输出合法 JSON。"),
                HumanMessage(
                    content=prompt
                    + "\n上次没有提取到候选。请重新审查是否遗漏了语义上明确、可跨会话复用的稳定信息；"
                    "不要依赖固定关键词。如果确实没有，仍返回空数组。"
                ),
            ]
        )
        return _parse_candidates(_message_text(retry.content))


def _memory_write_context(
    status: MemoryStatus, events: Sequence[MemoryMutation]
) -> str:
    changed = [item for item in events if item.event in {"ADD", "UPDATE", "DELETE"}]
    if changed:
        details = "、".join(f"{item.event}:{item.memory_key}" for item in changed)
        return f"成功（{details}）"
    if status == "write_degraded":
        return "失败，本轮信息没有确认保存"
    if events and all(item.event == "NOOP" for item in events):
        return "内容与已有记忆相同，无需更新"
    return "本轮没有可保存的长期记忆"


def _finalize_answer(
    answer: str, status: MemoryStatus, events: Sequence[MemoryMutation]
) -> str:
    """用真实持久化结果约束回答中的记忆确认，避免模型虚报成功。"""

    changed = [item for item in events if item.event in {"ADD", "UPDATE", "DELETE"}]
    cleaned = _UNVERIFIED_MEMORY_CLAIM.sub("", answer).strip()
    if changed:
        if any(item.event == "DELETE" for item in changed):
            confirmation = "相关长期记忆已删除。"
        else:
            confirmation = "这项信息已记录到长期记忆。"
        return f"{cleaned}\n\n{confirmation}" if cleaned else confirmation

    if status == "write_degraded":
        suffix = "长期记忆保存失败，本轮没有确认记录成功。"
        return f"{cleaned}\n\n{suffix}" if cleaned else suffix
    if events and all(item.event == "NOOP" for item in events):
        suffix = "这项信息已存在于长期记忆中，无需重复保存。"
        return f"{cleaned}\n\n{suffix}" if cleaned else suffix
    return cleaned or "已了解，但本轮没有生成可保存的长期记忆。"


def _memory_context(memories: Sequence[MemoryRecord]) -> str:
    """把召回结果格式化成带来源证据的、模型可读的文本块。"""

    if not memories:
        return "- 无相关长期记忆"
    lines = []
    for item in memories:
        evidence = []
        # observed_at 是用户表达时间，证据等级高于 created_at。旧数据缺少
        # observed_at 时只能披露首次保存时间，并明确二者不能等同。
        if item.observed_at:
            evidence.append(f"用户表达时间={_format_evidence_time(item.observed_at)}")
        elif item.created_at:
            evidence.append(
                f"记忆首次保存时间={_format_evidence_time(item.created_at)}"
                "（不等于原始表达时间）"
            )
        if item.source_thread_id:
            evidence.append(f"来源会话={item.source_thread_id}")
        suffix = f"；证据：{'；'.join(evidence)}" if evidence else "；无时间证据"
        lines.append(f"- [{item.memory_key}] {item.text}{suffix}")
    return "\n".join(lines)


def _format_evidence_time(value: str) -> str:
    """把 ES 中的 ISO 时间确定性转换为中文界面使用的北京时间。"""

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    local = parsed.astimezone(ZoneInfo("Asia/Shanghai"))
    return local.strftime("%Y年%m月%d日 %H:%M:%S（北京时间）")


def _message_text(content: Any) -> str:
    """兼容 OpenAI-compatible API 返回纯字符串或分块 content 的情况。"""

    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        values = []
        for item in content:
            if isinstance(item, str):
                values.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                values.append(item["text"])
        return "".join(values).strip()
    return str(content).strip()


def _parse_candidates(raw: str) -> list[MemoryCandidate]:
    """把不可信的模型文本解析为去重后的安全候选列表。"""

    # 部分模型即使被要求只返回 JSON，仍可能包一层 Markdown code fence。
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        return []
    values = payload.get("memories", []) if isinstance(payload, dict) else []
    if not isinstance(values, list):
        return []

    # 同一轮对同一 memory_key 只保留最后一个动作，避免一次模型输出对同一类别
    # 连续 ADD/DELETE 造成顺序依赖。真正的冲突更新由存储层按 memory_key 完成。
    by_key: dict[str, MemoryCandidate] = {}
    for item in values:
        if not isinstance(item, dict):
            continue
        memory_key = str(item.get("memory_key", "")).strip()
        action = str(item.get("action", "UPSERT")).strip().upper()
        text = str(item.get("text", "")).strip()
        if (
            memory_key not in ACTIVE_MEMORY_KEYS
            or not 3 <= len(memory_key) <= 128
            or not _MEMORY_KEY_PATTERN.fullmatch(memory_key)
            or action not in {"UPSERT", "DELETE"}
        ):
            continue
        liked_items: tuple[str, ...] = ()
        disliked_items: tuple[str, ...] = ()
        if memory_key in COLLECTION_MEMORY_KEYS and action == "UPSERT":
            raw_liked = item.get("liked_items", [])
            raw_disliked = item.get("disliked_items", [])
            if not isinstance(raw_liked, list) or not isinstance(raw_disliked, list):
                continue
            liked_items = _parse_memory_items(raw_liked)
            disliked_items = _parse_memory_items(raw_disliked)
            if not liked_items and not disliked_items:
                continue
            if set(liked_items) & set(disliked_items):
                continue
        elif action == "UPSERT" and not 1 <= len(text) <= 300:
            continue
        if action == "UPSERT" and len(text) > 300:
            continue
        # 即使模型违反 Prompt，也在应用层硬性拒绝订单、退款等业务状态进入记忆。
        candidate_content = " ".join((text, *liked_items, *disliked_items))
        if action == "UPSERT" and _TRANSACTION_FACT.search(candidate_content):
            continue
        by_key[memory_key] = MemoryCandidate(
            memory_key=memory_key,
            text=text if action == "UPSERT" else "",
            action=action,
            liked_items=liked_items,
            disliked_items=disliked_items,
        )
    return list(by_key.values())


def _parse_memory_items(values: list[Any]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            value
            for raw in values[:20]
            if 1 <= len(value := " ".join(str(raw).split())) <= 50
        )
    )
