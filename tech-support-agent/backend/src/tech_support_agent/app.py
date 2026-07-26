from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from queue import Queue
from threading import Thread
from typing import Iterable, Iterator
from uuid import uuid4
import json

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from .checkpointing import CheckpointStore
from .config import Settings
from .db import Base, create_session_factory, create_sqlite_engine
from .knowledge import KnowledgeService
from .llm import ManagerModelGateway
from .log_mcp import LogMCPService
from .memory import MemoryService
from .migrations import upgrade_schema
from .repository import Repository, load_documents_from_paths
from .schemas import (
    ChatRequest,
    ConversationDetailResponse,
    ConversationListItem,
    ConversationListResponse,
    IndexJobRequest,
    IndexJobResponse,
    MessageItem,
    ReplayComparison,
    ReplayResponse,
    SessionDetailResponse,
    TraceDetailResponse,
)
from .seeds import seed_database
from .workflow import AgentWorkflow, IdempotencyConflictError, NotFoundError


logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or Settings.from_yaml()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resolved_settings.data_dir.mkdir(parents=True, exist_ok=True)
        engine = create_sqlite_engine(resolved_settings.sqlite_path)
        Base.metadata.create_all(engine)
        upgrade_schema(engine)
        session_factory = create_session_factory(engine)
        repository = Repository(session_factory)
        interrupted_request_count = repository.mark_running_requests_interrupted()
        if interrupted_request_count:
            logger.warning(
                "Marked %s unfinished request(s) as interrupted after startup",
                interrupted_request_count,
            )
        knowledge_service = KnowledgeService(resolved_settings, repository)
        log_mcp_service = LogMCPService(resolved_settings)
        memory_service = MemoryService(resolved_settings)
        llm_service = ManagerModelGateway(resolved_settings)
        checkpoint_store = CheckpointStore(resolved_settings.checkpoint_path)
        with repository.session_scope() as session:
            seed_database(session)
        knowledge_bootstrap_warning: str | None = None
        try:
            knowledge_service.bootstrap_indices()
        except Exception as exc:
            knowledge_bootstrap_warning = str(exc)
            logger.warning("Knowledge bootstrap skipped: %s", exc)
        app.state.settings = resolved_settings
        app.state.repository = repository
        app.state.knowledge_service = knowledge_service
        app.state.knowledge_bootstrap_warning = knowledge_bootstrap_warning
        app.state.log_mcp_service = log_mcp_service
        app.state.memory_service = memory_service
        app.state.llm_service = llm_service
        app.state.checkpoint_store = checkpoint_store
        app.state.workflow = AgentWorkflow(
            resolved_settings,
            repository,
            knowledge_service,
            log_mcp_service,
            memory_service,
            llm_service,
            checkpoint_store,
        )
        try:
            yield
        finally:
            checkpoint_store.close()

    app = FastAPI(title=resolved_settings.app_name, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_allow_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.post("/api/v1/chat")
    async def chat(request: ChatRequest, raw_request: Request):
        workflow: AgentWorkflow = raw_request.app.state.workflow
        wants_stream = request.stream or "text/event-stream" in raw_request.headers.get(
            "accept", ""
        )
        if wants_stream:
            try:
                _, events = workflow.stream_chat_events(request)
            except IdempotencyConflictError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            return StreamingResponse(
                _stream_chat_events(_detach_stream_events(events)),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache, no-transform",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )
        try:
            # The manager loop calls synchronous LLM and MCP clients. Keep it
            # off the event loop so an in-flight investigation does not block
            # trace, conversation, or health requests.
            execution = await run_in_threadpool(workflow.execute_chat, request)
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return JSONResponse(content=execution.response.model_dump(mode="json"))

    @app.get("/api/v1/runtime-config")
    async def runtime_config(raw_request: Request):
        settings: Settings = raw_request.app.state.settings
        return {"chat_stream_base_url": settings.frontend_api_base_url}

    @app.get("/api/v1/conversations")
    async def list_conversations(raw_request: Request):
        repository: Repository = raw_request.app.state.repository
        archives = repository.list_conversations()
        return ConversationListResponse(
            items=[
                ConversationListItem(
                    thread_id=archive.thread_id,
                    title=archive.title,
                    latest_intent_type=archive.latest_intent_type,
                    last_activity_at=archive.last_activity_at,
                )
                for archive in archives
            ]
        )

    @app.get("/api/v1/conversations/{thread_id}")
    async def get_conversation(thread_id: str, raw_request: Request):
        repository: Repository = raw_request.app.state.repository
        archive, messages = repository.get_conversation_detail(thread_id)
        if archive is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        return ConversationDetailResponse(
            thread_id=thread_id,
            session_summary=archive.session_summary,
            messages=[
                MessageItem(
                    role=message.role,
                    content=message.content,
                    citations=message.citations,
                    created_at=message.created_at,
                )
                for message in messages
            ],
            trace_ids=archive.trace_ids,
            reasoning_available=bool(archive.trace_ids),
        )

    @app.get("/api/v1/sessions/{thread_id}")
    async def get_session(thread_id: str, raw_request: Request):
        repository: Repository = raw_request.app.state.repository
        workflow: AgentWorkflow = raw_request.app.state.workflow
        archive = repository.get_session_archive(thread_id)
        if archive is None:
            raise HTTPException(status_code=404, detail="session not found")
        checkpoint_info = workflow.get_checkpoint_summary(thread_id)
        return SessionDetailResponse(
            thread_id=archive.thread_id,
            session_status=archive.session_status,
            turn_count=archive.turn_count,
            session_summary=archive.session_summary,
            final_answer_summary=archive.final_answer_summary,
            latest_intent_type=archive.latest_intent_type,
            latest_failure_tag=archive.latest_failure_tag,
            trace_ids=archive.trace_ids,
            **checkpoint_info,
        )

    @app.get("/api/v1/traces/{trace_id}")
    async def get_trace(trace_id: str, raw_request: Request):
        repository: Repository = raw_request.app.state.repository
        workflow: AgentWorkflow = raw_request.app.state.workflow
        trace = repository.get_trace(trace_id)
        if trace is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return TraceDetailResponse(
            trace_id=trace.trace_id,
            thread_id=trace.thread_id,
            request_id=trace.request_id,
            user_query=trace.user_query,
            intent_type=trace.intent_type,
            tool_calls=trace.tool_calls,
            node_transitions=trace.node_transitions,
            middleware_events=trace.middleware_events,
            schema_validation_results=trace.schema_validation_results,
            final_answer=trace.final_answer,
            model_profile=trace.model_profile,
            model_calls=trace.model_calls,
            context_events=trace.context_events,
            token_usage=trace.token_usage,
            failure_tag=trace.failure_tag,
            checkpoint_info=workflow.get_checkpoint_summary(
                trace.thread_id,
                trace.request_id,
            ),
        )

    @app.post("/api/v1/traces/{trace_id}/replay")
    async def replay_trace(trace_id: str, raw_request: Request):
        workflow: AgentWorkflow = raw_request.app.state.workflow
        try:
            comparisons = workflow.replay_trace(trace_id)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ReplayResponse(
            trace_id=trace_id,
            comparisons=[ReplayComparison.model_validate(item) for item in comparisons],
        )

    @app.post("/api/v1/rag/index-jobs")
    async def create_index_job(job: IndexJobRequest, raw_request: Request):
        knowledge_service: KnowledgeService = raw_request.app.state.knowledge_service
        settings: Settings = raw_request.app.state.settings
        documents = (
            load_documents_from_paths(
                job.source_uris,
                project_key=settings.default_project_key,
            )
            if job.source_uris
            else []
        )
        result = knowledge_service.reindex(
            knowledge_base_id=job.knowledge_base_id,
            documents=documents,
            full_rebuild=job.full_rebuild,
        )
        return IndexJobResponse(
            job_id=f"index-job-{uuid4().hex[:10]}",
            status="accepted",
            indexed_documents=result.indexed_documents,
            indexed_chunks=result.indexed_chunks,
            backend_used=result.backend_used,
            index_name=result.index_name,
        )

    @app.get("/api/v1/domain/tickets/{ticket_id}")
    async def get_ticket(ticket_id: str, raw_request: Request):
        repository: Repository = raw_request.app.state.repository
        ticket = repository.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="ticket not found")
        return {
            "ticket_id": ticket.ticket_id,
            "request_id": ticket.request_id,
            "status": ticket.status,
            "assignment_status": ticket.assignment_status,
            "assignment_rule": ticket.assignment_rule,
            "summary": ticket.summary,
        }

    @app.get("/api/v1/domain/requests/{request_id}")
    async def get_request(request_id: str, raw_request: Request):
        repository: Repository = raw_request.app.state.repository
        request = repository.get_request(request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="request not found")
        return {
            "request_id": request.request_id,
            "status": request.status,
            "estimated_hours": request.estimated_hours,
            "resolved_hours": request.resolved_hours,
            "target_date": request.target_date,
        }

    @app.get("/api/v1/domain/support-ticket-notes")
    async def get_support_ticket_notes(
        raw_request: Request,
        ticketId: str | None = None,
        requestId: str | None = None,
        page: int = 1,
        pageSize: int = 20,
    ):
        repository: Repository = raw_request.app.state.repository
        notes = repository.get_support_ticket_notes(
            ticket_id=ticketId,
            request_id=requestId,
            limit=max(1, min(pageSize, 50)),
        )
        start = max(0, (page - 1) * pageSize)
        page_items = notes[start : start + pageSize]
        return {
            "items": [
                {
                    "ticket_id": note.ticket_id,
                    "request_id": note.request_id,
                    "note_type": note.note_type,
                    "note_text": note.note_text,
                    "operator": note.operator,
                    "created_at": note.created_at.isoformat(),
                }
                for note in page_items
            ]
        }

    return app


def _stream_chat_events(
    events: Iterable[tuple[str, dict[str, object]]]
) -> Iterator[str]:
    for index, (event_name, data) in enumerate(events, start=1):
        event_id = f"evt-{index}"
        payload = {**data, "event_id": event_id}
        yield f"event: {event_name}\nid: {event_id}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _detach_stream_events(
    events: Iterable[tuple[str, dict[str, object]]],
) -> Iterator[tuple[str, dict[str, object]]]:
    """Let Agent execution finish even when the browser closes an SSE connection."""
    queue: Queue[tuple[str, dict[str, object]] | None] = Queue()

    def produce_events() -> None:
        try:
            for event in events:
                queue.put(event)
        except Exception:
            logger.exception("Detached SSE Agent execution failed")
        finally:
            queue.put(None)

    Thread(target=produce_events, name="tech-support-agent-stream", daemon=True).start()
    while True:
        event = queue.get()
        if event is None:
            return
        yield event


def main() -> None:
    import uvicorn

    settings = Settings.from_yaml()
    uvicorn.run(
        "tech_support_agent.app:create_app",
        host=settings.server_host,
        port=settings.server_port,
        factory=True,
    )


if __name__ == "__main__":
    main()
