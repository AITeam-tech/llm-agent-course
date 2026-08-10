from __future__ import annotations

from .conversations import InMemoryConversationStore
from .llm import AnswerGenerator, OpenAIAnswerGenerator
from .models import (
    ChatRequest,
    ChatResponse,
    Citation,
    ConversationTurn,
    RetrievalView,
)
from .query import QueryOptimizer
from .retrieval import HybridRetriever


class RagChatService:
    def __init__(
        self,
        *,
        retriever: HybridRetriever,
        generator: AnswerGenerator,
        conversations: InMemoryConversationStore,
        optimizer: QueryOptimizer | None = None,
    ):
        self.retriever = retriever
        self.generator = generator
        self.conversations = conversations
        self.optimizer = optimizer or QueryOptimizer()

    def chat(self, request: ChatRequest) -> ChatResponse:
        conversation_id = self.conversations.get_or_create(request.conversation_id)
        history = self.conversations.history(conversation_id)
        optimized = self.optimizer.optimize(request.message, history)
        evidence, mode, warning = self.retriever.search(
            optimized.search_query,
            product_type=request.product_type,
        )
        self.conversations.append(conversation_id, ConversationTurn(role="user", content=request.message))
        if evidence:
            answer = self.generator.generate(
                message=request.message,
                history=history,
                evidence=evidence,
            )
            answer_evidence = evidence
        else:
            answer = "暂未检索到可用于确认该问题的企业规则，请补充商品类型或查看商品详情页。"
            answer_evidence = ()
        self.conversations.append(conversation_id, ConversationTurn(role="assistant", content=answer))
        return ChatResponse(
            conversation_id=conversation_id,
            answer=answer,
            citations=[
                Citation(
                    chunk_id=item.chunk_id,
                    title=item.title,
                    source_uri=item.source_uri,
                    source_version=item.source_version,
                    fragments=item.fragments,
                )
                for item in answer_evidence
            ],
            retrieval=RetrievalView(
                mode=mode,
                original_query=optimized.original_query,
                search_query=optimized.search_query,
                result_count=len(evidence),
                degraded_reason=warning,
            ),
        )
