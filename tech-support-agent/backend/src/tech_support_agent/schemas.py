from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


IntentType = Literal["knowledge_qa", "rule_explanation", "troubleshooting", "unknown"]
ToolName = Literal[
    "search_knowledge",
    "glob_code",
    "grep_code",
    "read_code",
    "get_business_context",
    "query_logs",
    "ask_user_clarification",
]
EvidenceToolName = Literal[
    "search_knowledge",
    "glob_code",
    "grep_code",
    "read_code",
    "get_business_context",
    "query_logs",
]
ToolOutcome = Literal[
    "success",
    "empty",
    "error",
    "needs_input",
    "blocked",
    "reused",
]


class SourceReference(BaseModel):
    source_type: str
    source_ref: str
    title: str | None = None
    snippet: str | None = None


class TimeRange(BaseModel):
    start: datetime | None = None
    end: datetime | None = None


class DisplayOptions(BaseModel):
    show_thinking: bool = False
    reasoning_display_mode: Literal["summary", "provider_raw_when_supported"] = "summary"


class ModelOptions(BaseModel):
    reasoning_effort: Literal["low", "medium", "high"] = "medium"


class Identifiers(BaseModel):
    ticketId: str | None = None
    requestId: str | None = None
    taskId: str | None = None
    planId: str | None = None


class ChatRequest(BaseModel):
    thread_id: str | None = None
    request_id: str = Field(default_factory=lambda: f"req-{uuid4().hex}")
    # The profile selects endpoint, transport and verified feature capabilities.
    model_profile: str | None = None
    provider: Literal["openai", "deepseek", "anthropic"] | None = None
    stream: bool = False
    remember_this_turn: bool = False
    user_query: str
    project_context: str | None = None
    runtime_context: dict[str, Any] = Field(default_factory=dict)
    display_options: DisplayOptions = Field(default_factory=DisplayOptions)
    model_options: ModelOptions = Field(default_factory=ModelOptions)
    identifiers: Identifiers = Field(default_factory=Identifiers)
    time_range: TimeRange | None = None

    @field_validator("user_query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("user_query must not be empty")
        return normalized


class ReasoningView(BaseModel):
    display_mode: Literal["none", "summary", "provider_raw"]
    provider: Literal["openai", "deepseek", "anthropic"]
    items: list[dict[str, Any]] = Field(default_factory=list)
    requires_continuation: bool = False
    redacted: bool = True


class FinalAnswerDraftSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_type: IntentType
    facts: list[str] = Field(default_factory=list)
    inferences: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    answer_text: str


class MoreEvidenceRequestSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1)
    missing_information: list[str] = Field(min_length=1)
    suggested_tool: EvidenceToolName | None = None


class ManagerDecisionSchema(BaseModel):
    action: Literal["call_tool", "ask_user", "finish", "request_more_evidence"]
    rationale: str
    goal: str | None = None
    tool_name: ToolName | None = None
    tool_arguments: dict[str, Any] = Field(default_factory=dict)
    clarification_question: str | None = None
    missing_inputs: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    suggested_tool: EvidenceToolName | None = None
    final_answer: FinalAnswerDraftSchema | None = None
    tool_call_id: str | None = None


class ToolEnvelope(BaseModel):
    tool_name: ToolName
    outcome: ToolOutcome = "success"
    summary: str
    key_facts: list[str] = Field(default_factory=list)
    key_evidence: list[dict[str, Any]] = Field(default_factory=list)
    structured_fields: dict[str, Any] = Field(default_factory=dict)
    source_refs: list[SourceReference] = Field(default_factory=list)
    replay_key: dict[str, Any] = Field(default_factory=dict)
    compressed: bool = True
    replayable: bool = True
    truncated: bool = False
    retryable: bool = False
    missing_inputs: list[str] = Field(default_factory=list)
    compression_reason: str | None = None


class FinalEvidenceItemSchema(BaseModel):
    tool_name: ToolName
    summary: str
    key_facts: list[str] = Field(default_factory=list)
    key_evidence: list[dict[str, Any]] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class FinalToolStatusSchema(BaseModel):
    tool_name: ToolName
    outcome: ToolOutcome
    summary: str
    retryable: bool = False
    missing_inputs: list[str] = Field(default_factory=list)


class FinalContextProjection(BaseModel):
    supported_evidence: list[FinalEvidenceItemSchema] = Field(default_factory=list)
    tool_status: list[FinalToolStatusSchema] = Field(default_factory=list)
    selected_source_refs: list[str] = Field(default_factory=list)
    omitted_counts: dict[str, int] = Field(default_factory=dict)
    token_count: int = 0


class EvidenceSummarySchema(BaseModel):
    facts: list[str] = Field(default_factory=list)
    inferences: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    citations: list[SourceReference] = Field(default_factory=list)


class FinalAnswerSchema(BaseModel):
    intent_type: IntentType
    facts: list[str] = Field(default_factory=list)
    inferences: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    citations: list[SourceReference] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    answer_text: str


class ChatResponse(BaseModel):
    thread_id: str
    request_id: str
    trace_id: str
    intent_type: IntentType
    status: Literal["completed"]
    facts: list[str]
    inferences: list[str]
    open_questions: list[str]
    citations: list[SourceReference]
    next_steps: list[str]
    reasoning_view: ReasoningView
    answer_text: str


class ConversationListItem(BaseModel):
    thread_id: str
    title: str
    latest_intent_type: str | None = None
    last_activity_at: datetime


class ConversationListResponse(BaseModel):
    items: list[ConversationListItem]


class MessageItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    citations: list[SourceReference] = Field(default_factory=list)
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    thread_id: str
    session_summary: str
    messages: list[MessageItem]
    trace_ids: list[str] = Field(default_factory=list)
    reasoning_available: bool = False


class SessionDetailResponse(BaseModel):
    thread_id: str
    session_status: str
    turn_count: int
    session_summary: str
    final_answer_summary: str
    latest_intent_type: str | None = None
    latest_failure_tag: str | None = None
    trace_ids: list[str] = Field(default_factory=list)
    checkpoint_available: bool = False
    checkpoint_id: str | None = None
    checkpoint_ns: str | None = None
    checkpoint_history_count: int = 0
    checkpoint_value_keys: list[str] = Field(default_factory=list)


class TraceDetailResponse(BaseModel):
    trace_id: str
    thread_id: str
    request_id: str
    user_query: str
    intent_type: str
    tool_calls: list[dict[str, Any]]
    node_transitions: list[dict[str, Any]]
    middleware_events: list[dict[str, Any]]
    schema_validation_results: list[dict[str, Any]]
    final_answer: dict[str, Any]
    model_profile: str | None = None
    model_calls: list[dict[str, Any]] = Field(default_factory=list)
    context_events: list[dict[str, Any]] = Field(default_factory=list)
    token_usage: dict[str, Any] = Field(default_factory=dict)
    failure_tag: str | None = None
    checkpoint_info: dict[str, Any] = Field(default_factory=dict)


class ReplayComparison(BaseModel):
    tool_name: str
    source_ref: str | None = None
    old_summary: str
    new_summary: str
    changed: bool


class ReplayResponse(BaseModel):
    trace_id: str
    comparisons: list[ReplayComparison]


class IndexJobRequest(BaseModel):
    knowledge_base_id: str = "kb-tech-support"
    source_type: Literal["markdown", "feishu", "pdf", "word", "html"] = "markdown"
    source_uris: list[str] = Field(default_factory=list)
    full_rebuild: bool = False


class IndexJobResponse(BaseModel):
    job_id: str
    status: Literal["accepted"]
    indexed_documents: int
    indexed_chunks: int
    backend_used: str
    index_name: str
