from __future__ import annotations

import json
from typing import Protocol, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

from .config import Settings
from .models import ConversationTurn, SearchHit
from .query import QueryRewriteUnavailableError


class AnswerGenerator(Protocol):
    def generate(
        self,
        *,
        message: str,
        history: Sequence[ConversationTurn],
        evidence: Sequence[SearchHit],
    ) -> str: ...


class OpenAIQueryRewriter:
    """Uses the configured chat model to produce one standalone search query."""

    # 改写超时（秒）：当前教学实现使用 30 秒；生产环境应设置短超时（如 2-3 秒）
    # 并配合熔断和恢复策略，避免慢模型阻塞整个检索链路。
    _TIMEOUT = 30

    def __init__(self, settings: Settings):
        self.settings = settings
        self._model = None

    def rewrite(
        self, *, message: str, history: Sequence[ConversationTurn]
    ) -> str:
        # 客服回复不是可信事实来源，不将其内容传给改写模型。
        user_facts = [
            f"用户：{turn.content}"
            for turn in history[-6:]
            if turn.role == "user"
        ]
        # 用户消息总长度不超过 800 字符
        user_text = "\n".join(user_facts)[:800]
        history_text = f"用户事实：\n{user_text or '无'}"

        system_prompt = """你是电商知识库的查询改写器，不回答用户问题。
根据最近对话和当前用户问题，生成一句可独立用于知识库检索的中文查询。
只能使用用户明确陈述的事实作为依据；不要将历史客服回复作为事实来源。
当前问题已经完整时，保留其意图并将口语改为业务术语。
保留订单号、错误码、SKU、日期和金额等精确标识符，原样写入查询。
只输出 JSON，不要使用 Markdown：{"search_query":"..."}"""
        try:
            response = self._get_model().invoke(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(
                        content=(
                            f"{history_text}\n\n"
                            f"当前用户问题：{message}"
                        )
                    ),
                ]
            )
            payload = json.loads(_response_text(response.content))
            search_query = payload.get("search_query") if isinstance(payload, dict) else None
            if not isinstance(search_query, str) or not search_query.strip():
                raise ValueError("search_query is missing")
            return search_query.strip()[:2000]
        except Exception as exc:
            raise QueryRewriteUnavailableError("Query rewrite is unavailable") from exc

    def _get_model(self):
        if self._model is None:
            self.settings.require_llm()
            from langchain_openai import ChatOpenAI

            self._model = ChatOpenAI(
                model=self.settings.llm_model_id,
                api_key=self.settings.llm_api_key,
                base_url=self.settings.llm_base_url,
                temperature=0,
                timeout=self._TIMEOUT,
                max_retries=1,
            )
        return self._model


class OpenAIAnswerGenerator:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._model = None

    def generate(
        self,
        *,
        message: str,
        history: Sequence[ConversationTurn],
        evidence: Sequence[SearchHit],
    ) -> str:
        model = self._get_model()
        history_text = "\n".join(
            f"用户事实：{turn.content}"
            for turn in history[-4:]
            if turn.role == "user"
        )
        evidence_text = "\n\n".join(
            f"[证据 {index}] {item.title} / "
            f"{' | '.join(dict.fromkeys(fragment.section_path for fragment in item.fragments if fragment.section_path))}\n"
            f"{item.expanded_context or item.content}"
            for index, item in enumerate(evidence, start=1)
        )
        system_prompt = """你是电商客服。只能依据提供的企业规则证据回答。
不要编造日期、物流状态、订单信息或政策；证据不足时直接说明无法确认。
回答简洁、中文、明确说明适用条件。不要在答案里虚构引用编号。"""
        response = model.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(
                    content=(
                        f"用户历史事实（客服回复不作为事实来源）：\n{history_text or '无'}\n\n"
                        f"企业规则证据：\n{evidence_text}\n\n"
                        f"用户问题：{message}"
                    )
                ),
            ]
        )
        content = response.content
        if isinstance(content, list):
            content = "".join(str(item) for item in content)
        answer = str(content).strip()
        if not answer:
            raise RuntimeError("The remote LLM returned an empty answer")
        return answer

    def _get_model(self):
        if self._model is None:
            self.settings.require_llm()
            from langchain_openai import ChatOpenAI

            self._model = ChatOpenAI(
                model=self.settings.llm_model_id,
                api_key=self.settings.llm_api_key,
                base_url=self.settings.llm_base_url,
                temperature=0,
                timeout=60,
                max_retries=1,
            )
        return self._model


def _response_text(content: object) -> str:
    if isinstance(content, list):
        content = "".join(str(item) for item in content)
    text = str(content).strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    return text
