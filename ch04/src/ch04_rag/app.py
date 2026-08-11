from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .config import ConfigurationError, Settings
from .conversations import InMemoryConversationStore
from .llm import AnswerGenerator, OpenAIAnswerGenerator, OpenAIQueryRewriter
from .models import ChatRequest, ChatResponse, HealthResponse
from .query import QueryOptimizer
from .retrieval import HybridRetriever, RetrievalUnavailableError
from .service import RagChatService


def create_app(
    settings: Settings | None = None,
    *,
    retriever: HybridRetriever | None = None,
    generator: AnswerGenerator | None = None,
    conversations: InMemoryConversationStore | None = None,
    optimizer: QueryOptimizer | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    resolved_retriever = retriever or HybridRetriever(resolved_settings)
    resolved_generator = generator or OpenAIAnswerGenerator(resolved_settings)
    resolved_conversations = conversations or InMemoryConversationStore(
        max_turns=resolved_settings.max_history_turns
    )
    resolved_optimizer = optimizer or QueryOptimizer(
        rewriter=OpenAIQueryRewriter(resolved_settings),
        protected_entity_patterns=resolved_settings.query_protected_entity_patterns,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = resolved_settings
        app.state.retriever = resolved_retriever
        app.state.service = RagChatService(
            retriever=resolved_retriever,
            generator=resolved_generator,
            conversations=resolved_conversations,
            optimizer=resolved_optimizer,
        )
        yield

    app = FastAPI(title="Chapter 4 RAG", lifespan=lifespan)

    @app.get("/healthz", response_model=HealthResponse)
    async def healthz(request: Request) -> HealthResponse:
        service_retriever: HybridRetriever = request.app.state.retriever
        try:
            await run_in_threadpool(service_retriever.health)
            elasticsearch = "ready"
        except RetrievalUnavailableError:
            elasticsearch = "unavailable"
        llm = "configured" if request.app.state.settings.llm_remote_enabled else "unconfigured"
        return HealthResponse(elasticsearch=elasticsearch, llm=llm)

    @app.post("/api/v1/chat", response_model=ChatResponse)
    async def chat(request_body: ChatRequest, request: Request) -> ChatResponse:
        if (
            request_body.product_type
            and request.app.state.settings.product_types
            and request_body.product_type not in request.app.state.settings.product_types
        ):
            raise HTTPException(status_code=422, detail="Unsupported product_type")
        service: RagChatService = request.app.state.service
        try:
            return await run_in_threadpool(service.chat, request_body)
        except ConfigurationError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RetrievalUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Remote answer generation failed") from exc

    return app


app = create_app()
