from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import re
from typing import Any, Iterable

from sqlalchemy import desc, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from .db import utcnow
from .models import (
    AuditLogRecord,
    SupportTicketRecord,
    SupportTicketNoteRecord,
    MessageLogRecord,
    ServiceRequestRecord,
    ProviderArtifactRecord,
    ReasoningViewRecord,
    RequestRegistryRecord,
    SessionArchiveRecord,
    TraceLogRecord,
)


TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{1,4}")


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN_PATTERN.findall(text)]


class Repository:
    def __init__(self, session_factory: sessionmaker):
        self._session_factory = session_factory

    @contextmanager
    def session_scope(self) -> Iterable[Session]:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def payload_hash(payload: dict[str, Any]) -> str:
        normalized = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def get_request_record(self, thread_id: str, request_id: str) -> RequestRegistryRecord | None:
        with self.session_scope() as session:
            return session.execute(
                select(RequestRegistryRecord).where(
                    RequestRegistryRecord.thread_id == thread_id,
                    RequestRegistryRecord.request_id == request_id,
                )
            ).scalar_one_or_none()

    def register_request_start(
        self,
        *,
        thread_id: str,
        request_id: str,
        payload_hash: str,
        trace_id: str,
    ) -> None:
        with self.session_scope() as session:
            record = session.execute(
                select(RequestRegistryRecord).where(
                    RequestRegistryRecord.thread_id == thread_id,
                    RequestRegistryRecord.request_id == request_id,
                )
            ).scalar_one_or_none()
            if record is None:
                session.add(
                    RequestRegistryRecord(
                        thread_id=thread_id,
                        request_id=request_id,
                        payload_hash=payload_hash,
                        status="running",
                        trace_id=trace_id,
                    )
                )
                return
            record.payload_hash = payload_hash
            record.status = "running"
            record.trace_id = trace_id

    def complete_request(
        self,
        *,
        thread_id: str,
        request_id: str,
        response_body: dict[str, Any],
    ) -> None:
        with self.session_scope() as session:
            record = session.execute(
                select(RequestRegistryRecord).where(
                    RequestRegistryRecord.thread_id == thread_id,
                    RequestRegistryRecord.request_id == request_id,
                )
            ).scalar_one()
            record.status = "completed"
            record.response_body = response_body

    def mark_running_requests_interrupted(self) -> int:
        """Reconcile requests abandoned by a process restart without deleting history."""
        with self.session_scope() as session:
            records = list(
                session.execute(
                    select(RequestRegistryRecord).where(
                        RequestRegistryRecord.status == "running"
                    )
                ).scalars()
            )
            for record in records:
                record.status = "interrupted"
            return len(records)

    def next_sequence_no(self, thread_id: str) -> int:
        with self.session_scope() as session:
            seq_no = session.execute(
                select(func.max(MessageLogRecord.seq_no)).where(
                    MessageLogRecord.thread_id == thread_id
                )
            ).scalar_one()
            return int(seq_no or 0) + 1

    def add_message(
        self,
        *,
        message_id: str,
        thread_id: str,
        request_id: str,
        trace_id: str,
        seq_no: int,
        role: str,
        content: str,
        citations: list[dict[str, Any]] | None = None,
    ) -> None:
        with self.session_scope() as session:
            exists = session.execute(
                select(MessageLogRecord.message_id).where(
                    MessageLogRecord.message_id == message_id
                )
            ).scalar_one_or_none()
            if exists:
                return
            session.add(
                MessageLogRecord(
                    message_id=message_id,
                    thread_id=thread_id,
                    request_id=request_id,
                    trace_id=trace_id,
                    seq_no=seq_no,
                    role=role,
                    content=content,
                    citations=citations or [],
                )
            )

    def list_recent_messages(self, thread_id: str, limit: int = 6) -> list[dict[str, Any]]:
        with self.session_scope() as session:
            rows = session.execute(
                select(MessageLogRecord)
                .where(MessageLogRecord.thread_id == thread_id)
                .order_by(desc(MessageLogRecord.seq_no))
                .limit(limit)
            ).scalars()
            items = list(rows)
        return [
            {
                "role": row.role,
                "content": row.content,
                "citations": row.citations,
                "created_at": row.created_at.isoformat(),
            }
            for row in reversed(items)
        ]

    def list_completed_context_turns_after(
        self,
        *,
        thread_id: str,
        after_seq_no: int = 0,
    ) -> list[dict[str, Any]]:
        """Return complete persisted turns and their complete tool protocol pairs.

        A request is eligible only after its response and trace have both been
        persisted. This keeps a just-written current user message, interrupted
        requests, and partial tool executions out of rolling compaction.
        """
        with self.session_scope() as session:
            requests = list(
                session.execute(
                    select(RequestRegistryRecord)
                    .where(
                        RequestRegistryRecord.thread_id == thread_id,
                        RequestRegistryRecord.status == "completed",
                    )
                    .order_by(RequestRegistryRecord.created_at)
                ).scalars()
            )
            if not requests:
                return []

            request_ids = [record.request_id for record in requests]
            messages = list(
                session.execute(
                    select(MessageLogRecord)
                    .where(
                        MessageLogRecord.thread_id == thread_id,
                        MessageLogRecord.request_id.in_(request_ids),
                        MessageLogRecord.seq_no > after_seq_no,
                    )
                    .order_by(MessageLogRecord.seq_no)
                ).scalars()
            )
            traces = list(
                session.execute(
                    select(TraceLogRecord)
                    .where(
                        TraceLogRecord.thread_id == thread_id,
                        TraceLogRecord.request_id.in_(request_ids),
                    )
                ).scalars()
            )

        traces_by_request = {trace.request_id: trace for trace in traces}
        grouped: dict[str, list[MessageLogRecord]] = {}
        for message in messages:
            grouped.setdefault(message.request_id, []).append(message)

        turns: list[dict[str, Any]] = []
        for request in requests:
            turn_messages = grouped.get(request.request_id, [])
            if not turn_messages or not any(
                message.role == "assistant" for message in turn_messages
            ):
                continue
            trace = traces_by_request.get(request.request_id)
            turns.append(
                {
                    "request_id": request.request_id,
                    "trace_id": request.trace_id,
                    "start_seq_no": turn_messages[0].seq_no,
                    "end_seq_no": turn_messages[-1].seq_no,
                    "messages": [
                        {
                            "seq_no": message.seq_no,
                            "role": message.role,
                            "content": message.content,
                            "citations": list(message.citations or []),
                        }
                        for message in turn_messages
                    ],
                    "tool_calls": list(trace.tool_calls or []) if trace else [],
                    "context_events": self._complete_context_events(
                        list(trace.context_events or []) if trace else []
                    ),
                }
            )
        return sorted(turns, key=lambda turn: int(turn["end_seq_no"]))

    @staticmethod
    def _complete_context_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep only persisted call/result pairs that can be replayed safely."""
        pending: dict[str, dict[str, Any]] = {}
        complete: list[dict[str, Any]] = []
        for event in events:
            call_id = str(event.get("call_id") or "")
            if event.get("type") == "model_tool_call" and call_id:
                pending[call_id] = event
            elif event.get("type") == "tool_result" and call_id:
                call = pending.pop(call_id, None)
                if call is not None:
                    complete.extend([call, event])
        return complete

    def compare_and_set_context_summary(
        self,
        *,
        thread_id: str,
        expected_version: int,
        context_summary: str,
        covered_seq_no: int,
        covered_request_id: str,
    ) -> bool:
        """Atomically advance private context memory without losing a race."""
        with self.session_scope() as session:
            result = session.execute(
                update(SessionArchiveRecord)
                .where(
                    SessionArchiveRecord.thread_id == thread_id,
                    SessionArchiveRecord.context_summary_version == expected_version,
                    SessionArchiveRecord.context_summary_covered_seq_no <= covered_seq_no,
                )
                .values(
                    context_summary=context_summary,
                    context_summary_covered_seq_no=covered_seq_no,
                    context_summary_covered_request_id=covered_request_id,
                    context_summary_version=expected_version + 1,
                    context_summary_updated_at=utcnow(),
                )
            )
            return bool(result.rowcount)

    def upsert_session_archive(
        self,
        *,
        thread_id: str,
        title: str,
        session_status: str,
        session_summary: str,
        final_answer_summary: str,
        latest_intent_type: str | None,
        latest_failure_tag: str | None,
        latest_citations: list[dict[str, Any]],
        trace_id: str,
    ) -> None:
        with self.session_scope() as session:
            record = session.get(SessionArchiveRecord, thread_id)
            if record is None:
                session.add(
                    SessionArchiveRecord(
                        thread_id=thread_id,
                        title=title,
                        session_status=session_status,
                        turn_count=1,
                        session_summary=session_summary,
                        final_answer_summary=final_answer_summary,
                        latest_intent_type=latest_intent_type,
                        latest_failure_tag=latest_failure_tag,
                        latest_citations=latest_citations,
                        trace_ids=[trace_id],
                    )
                )
                return
            record.title = record.title or title
            record.session_status = session_status
            record.turn_count += 1
            record.last_activity_at = utcnow()
            record.session_summary = session_summary
            record.final_answer_summary = final_answer_summary
            record.latest_intent_type = latest_intent_type
            record.latest_failure_tag = latest_failure_tag
            record.latest_citations = latest_citations
            record.trace_ids = list(dict.fromkeys([*record.trace_ids, trace_id]))

    def get_session_archive(self, thread_id: str) -> SessionArchiveRecord | None:
        with self.session_scope() as session:
            return session.get(SessionArchiveRecord, thread_id)

    def list_conversations(self, limit: int = 20) -> list[SessionArchiveRecord]:
        with self.session_scope() as session:
            return list(
                session.execute(
                    select(SessionArchiveRecord)
                    .order_by(desc(SessionArchiveRecord.last_activity_at))
                    .limit(limit)
                ).scalars()
            )

    def get_conversation_detail(
        self, thread_id: str
    ) -> tuple[SessionArchiveRecord | None, list[MessageLogRecord]]:
        with self.session_scope() as session:
            archive = session.get(SessionArchiveRecord, thread_id)
            messages = list(
                session.execute(
                    select(MessageLogRecord)
                    .where(MessageLogRecord.thread_id == thread_id)
                    .order_by(MessageLogRecord.seq_no)
                ).scalars()
            )
            return archive, messages

    def get_ticket(self, ticket_id: str) -> SupportTicketRecord | None:
        with self.session_scope() as session:
            return session.get(SupportTicketRecord, ticket_id)

    def get_request(self, request_id: str) -> ServiceRequestRecord | None:
        with self.session_scope() as session:
            return session.get(ServiceRequestRecord, request_id)

    def get_support_ticket_notes(
        self,
        *,
        ticket_id: str | None,
        request_id: str | None,
        limit: int = 20,
    ) -> list[SupportTicketNoteRecord]:
        with self.session_scope() as session:
            conditions = []
            if ticket_id:
                conditions.append(SupportTicketNoteRecord.ticket_id == ticket_id)
            if request_id:
                conditions.append(SupportTicketNoteRecord.request_id == request_id)
            if not conditions:
                return []
            return list(
                session.execute(
                    select(SupportTicketNoteRecord)
                    .where(or_(*conditions))
                    .order_by(desc(SupportTicketNoteRecord.created_at))
                    .limit(limit)
                ).scalars()
            )

    def save_trace(self, payload: dict[str, Any]) -> None:
        with self.session_scope() as session:
            session.merge(TraceLogRecord(**payload))

    def get_trace(self, trace_id: str) -> TraceLogRecord | None:
        with self.session_scope() as session:
            return session.get(TraceLogRecord, trace_id)

    def get_latest_trace_for_thread(self, thread_id: str) -> TraceLogRecord | None:
        with self.session_scope() as session:
            archive = session.get(SessionArchiveRecord, thread_id)
            if archive and archive.trace_ids:
                latest_id = archive.trace_ids[-1]
                trace = session.get(TraceLogRecord, latest_id)
                if trace is not None:
                    return trace
            return session.execute(
                select(TraceLogRecord)
                .where(TraceLogRecord.thread_id == thread_id)
                .order_by(desc(TraceLogRecord.created_at))
                .limit(1)
            ).scalar_one_or_none()

    def save_audit_logs(self, trace_id: str, tool_calls: list[dict[str, Any]]) -> None:
        with self.session_scope() as session:
            for tool_call in tool_calls:
                session.add(
                    AuditLogRecord(
                        trace_id=trace_id,
                        tool_name=tool_call["tool_name"],
                        summary=tool_call,
                    )
                )

    def list_audit_logs(self, trace_id: str) -> list[AuditLogRecord]:
        with self.session_scope() as session:
            return list(
                session.execute(
                    select(AuditLogRecord)
                    .where(AuditLogRecord.trace_id == trace_id)
                    .order_by(AuditLogRecord.id)
                ).scalars()
            )

    def save_provider_artifact(
        self,
        *,
        thread_id: str,
        provider_name: str,
        continuation_mode: str,
        artifact: dict[str, Any],
    ) -> None:
        with self.session_scope() as session:
            session.add(
                ProviderArtifactRecord(
                    thread_id=thread_id,
                    provider_name=provider_name,
                    continuation_mode=continuation_mode,
                    artifact=artifact,
                )
            )

    def get_latest_provider_artifact(
        self,
        *,
        thread_id: str,
        profile_id: str,
    ) -> dict[str, Any] | None:
        with self.session_scope() as session:
            record = session.execute(
                select(ProviderArtifactRecord)
                .where(
                    ProviderArtifactRecord.thread_id == thread_id,
                    ProviderArtifactRecord.provider_name == profile_id,
                )
                .order_by(desc(ProviderArtifactRecord.id))
                .limit(1)
            ).scalar_one_or_none()
            return dict(record.artifact) if record else None

    def save_reasoning_view(
        self,
        *,
        trace_id: str,
        thread_id: str,
        display_mode: str,
        provider_name: str,
        payload: dict[str, Any],
    ) -> None:
        with self.session_scope() as session:
            session.add(
                ReasoningViewRecord(
                    trace_id=trace_id,
                    thread_id=thread_id,
                    display_mode=display_mode,
                    provider_name=provider_name,
                    payload=payload,
                )
            )


def split_document(text: str, chunk_size: int = 180) -> list[str]:
    text = text.strip()
    if len(text) <= chunk_size:
        return [text]
    return [text[index : index + chunk_size] for index in range(0, len(text), chunk_size)]


def load_documents_from_paths(
    paths: list[str],
    *,
    project_key: str,
) -> list[dict[str, Any]]:
    from .knowledge_ingest import load_documents_from_paths as load_knowledge_documents

    return load_knowledge_documents(paths, project_key=project_key)
