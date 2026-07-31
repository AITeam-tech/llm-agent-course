from __future__ import annotations

from typing import Protocol, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

from .config import Settings
from .models import ConversationTurn, SearchHit


class AnswerGenerator(Protocol):
    def generate(
        self,
        *,
        message: str,
        history: Sequence[ConversationTurn],
        evidence: Sequence[SearchHit],
    ) -> str: ...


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
            f"{'用户' if turn.role == 'user' else '客服'}：{turn.content}"
            for turn in history[-4:]
        )
        evidence_text = "\n\n".join(
            f"[证据 {index}] {item.title} / {item.section_path}\n{item.content}"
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
                        f"最近对话：\n{history_text or '无'}\n\n"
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
