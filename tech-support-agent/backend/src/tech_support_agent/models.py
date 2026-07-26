from __future__ import annotations

from sqlalchemy import Boolean, DateTime, Float, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, utcnow


class SupportTicketRecord(Base):
    __tablename__ = "support_tickets"

    ticket_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    requester_name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(64))
    assignment_status: Mapped[str] = mapped_column(String(64))
    assignment_rule: Mapped[str] = mapped_column(String(128))
    assigned_to: Mapped[str | None] = mapped_column(String(128), nullable=True)
    summary: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(32))
    last_action: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class ServiceRequestRecord(Base):
    __tablename__ = "service_requests"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    service_name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(64))
    estimated_hours: Mapped[float] = mapped_column(Float)
    resolved_hours: Mapped[float] = mapped_column(Float)
    target_date: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupportTicketNoteRecord(Base):
    __tablename__ = "support_ticket_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    note_type: Mapped[str] = mapped_column(String(64))
    note_text: Mapped[str] = mapped_column(Text)
    operator: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class MessageLogRecord(Base):
    __tablename__ = "message_logs"

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    seq_no: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    citations: Mapped[list[dict]] = mapped_column(JSON, default=list)
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class SessionArchiveRecord(Base):
    __tablename__ = "session_archives"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    session_status: Mapped[str] = mapped_column(String(32))
    first_query_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_activity_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    session_summary: Mapped[str] = mapped_column(Text, default="")
    # Private model memory. These fields intentionally stay out of the
    # conversation/session response schemas; message_logs and trace_logs remain
    # the immutable source of truth for the full transcript and tool evidence.
    context_summary: Mapped[str] = mapped_column(Text, default="")
    context_summary_covered_seq_no: Mapped[int] = mapped_column(Integer, default=0)
    context_summary_covered_request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    context_summary_version: Mapped[int] = mapped_column(Integer, default=0)
    context_summary_updated_at: Mapped[object | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    final_answer_summary: Mapped[str] = mapped_column(Text, default="")
    latest_intent_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_failure_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_citations: Mapped[list[dict]] = mapped_column(JSON, default=list)
    trace_ids: Mapped[list[str]] = mapped_column(JSON, default=list)


class RequestRegistryRecord(Base):
    __tablename__ = "request_registry"
    __table_args__ = (UniqueConstraint("thread_id", "request_id", name="uq_request"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    payload_hash: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32))
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    response_body: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TraceLogRecord(Base):
    __tablename__ = "trace_logs"

    trace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    user_query: Mapped[str] = mapped_column(Text)
    intent_type: Mapped[str] = mapped_column(String(64))
    identifiers: Mapped[dict] = mapped_column(JSON, default=dict)
    workflow_version: Mapped[str] = mapped_column(String(32), default="mvp-v1")
    prompt_version: Mapped[str] = mapped_column(String(32), default="mvp-v1")
    provider_name: Mapped[str] = mapped_column(String(32))
    model_profile: Mapped[str] = mapped_column(String(96), default="")
    reasoning_display_mode: Mapped[str] = mapped_column(String(32))
    provider_continuation_mode: Mapped[str] = mapped_column(String(64))
    tool_calls: Mapped[list[dict]] = mapped_column(JSON, default=list)
    node_transitions: Mapped[list[dict]] = mapped_column(JSON, default=list)
    middleware_events: Mapped[list[dict]] = mapped_column(JSON, default=list)
    schema_validation_results: Mapped[list[dict]] = mapped_column(JSON, default=list)
    final_answer: Mapped[dict] = mapped_column(JSON, default=dict)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    token_usage: Mapped[dict] = mapped_column(JSON, default=dict)
    model_calls: Mapped[list[dict]] = mapped_column(JSON, default=list)
    context_events: Mapped[list[dict]] = mapped_column(JSON, default=list)
    failure_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLogRecord(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    tool_name: Mapped[str] = mapped_column(String(64))
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProviderArtifactRecord(Base):
    __tablename__ = "provider_artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    provider_name: Mapped[str] = mapped_column(String(32))
    continuation_mode: Mapped[str] = mapped_column(String(64))
    artifact: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReasoningViewRecord(Base):
    __tablename__ = "reasoning_views"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(String(64), index=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    display_mode: Mapped[str] = mapped_column(String(32))
    provider_name: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
