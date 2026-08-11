from __future__ import annotations

import json

from .config import Settings, project_root
from .conversations import InMemoryConversationStore
from .ingest import expand_markdown_sources, load_markdown_documents
from .llm import OpenAIAnswerGenerator, OpenAIQueryRewriter
from .models import ChatRequest
from .query import QueryOptimizer
from .retrieval import HybridRetriever
from .service import RagChatService


def main() -> None:
    settings = Settings.from_env()
    settings.require_llm()
    retriever = HybridRetriever(settings)
    source_root = project_root() / "knowledge"
    documents = load_markdown_documents(expand_markdown_sources(source_root), source_root=project_root().parent)
    index_result = retriever.reindex(documents, full_rebuild=True)
    service = RagChatService(
        retriever=retriever,
        generator=OpenAIAnswerGenerator(settings),
        conversations=InMemoryConversationStore(max_turns=settings.max_history_turns),
        optimizer=QueryOptimizer(
            rewriter=OpenAIQueryRewriter(settings),
            protected_entity_patterns=settings.query_protected_entity_patterns,
        ),
    )
    response = service.chat(
        ChatRequest(message="我买的预售商品什么时候发货？", product_type="presale")
    )
    if not response.answer or not response.citations:
        raise SystemExit("Real E2E failed: Chat response is missing an answer or citations")
    if not any(citation.source_uri.endswith("presale-shipping.md") for citation in response.citations):
        raise SystemExit("Real E2E failed: the pre-sale rule was not cited")
    if not response.retrieval.mode.startswith("hybrid_rrf"):
        raise SystemExit("Real E2E failed: hybrid retrieval was not used")
    print(
        json.dumps(
            {
                "indexed_documents": index_result.indexed_documents,
                "indexed_chunks": index_result.indexed_chunks,
                "retrieval_mode": response.retrieval.mode,
                "citation_files": [citation.source_uri.rsplit("/", 1)[-1] for citation in response.citations],
                "answer_length": len(response.answer),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
