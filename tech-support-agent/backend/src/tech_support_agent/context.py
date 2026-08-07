from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Callable, Iterable, cast

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from .schemas import (
    FinalContextProjection,
    FinalEvidenceItemSchema,
    FinalToolStatusSchema,
    ToolOutcome,
)


TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{1,4}")


@dataclass(frozen=True)
class ContextAssembly:
    messages: list[BaseMessage]
    tokens_before_trim: int
    tokens_after_trim: int
    fits_budget: bool
    # Kept for trace/API compatibility. Unified compaction is performed by the
    # workflow before this renderer is called.
    compaction_applied: bool = False
    compaction_summary: str = ""
    final_context_projection: dict[str, Any] | None = None


class ContextAssembler:
    """Deterministically render the request-scoped model context.

    This component deliberately does not summarize or drop history. The
    workflow owns the unified rolling compaction and passes only protocol
    pairs that have not already been represented by session memory.
    """

    def __init__(self, token_counter: Callable[[list[BaseMessage]], int] | None = None):
        self._token_counter = token_counter or self._fallback_token_count

    def assemble(
        self,
        *,
        system_prompt: str,
        user_query: str,
        conversation_summary: str,
        recent_messages: list[dict[str, Any]],
        context_events: list[dict[str, Any]],
        runtime_context: dict[str, Any],
        known_identifiers: dict[str, Any],
        time_range: dict[str, Any],
        executed_tools: list[dict[str, Any]],
        input_budget_tokens: int,
        tool_schema_tokens: int,
        max_recent_messages: int,
        max_recent_tool_results: int,
        compaction_enabled: bool = False,
        compaction_max_summary_tokens: int = 0,
        compaction_retain_recent_messages: int = 0,
        compaction_retain_recent_tool_results: int = 0,
        current_tool_state: list[dict[str, Any]] | None = None,
        retain_current_tool_pairs: int | None = None,
        tool_context_mode: str = "protocol_pairs",
        history_turns: list[dict[str, Any]] | None = None,
        agent_state: dict[str, Any] | None = None,
    ) -> ContextAssembly:
        del (
            max_recent_messages,
            max_recent_tool_results,
            compaction_enabled,
            compaction_max_summary_tokens,
            compaction_retain_recent_messages,
            compaction_retain_recent_tool_results,
        )
        if tool_context_mode not in {"protocol_pairs", "evidence"}:
            raise ValueError(f"Unsupported tool context mode: {tool_context_mode}")

        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
        messages.append(self._session_memory_message(conversation_summary))
        # Manager replays each durable turn as one chronological unit.  Final
        # answering deliberately retains the historical message-only view and
        # receives current evidence through its dedicated projection below.
        if history_turns and tool_context_mode == "protocol_pairs":
            messages.extend(self._history_turn_messages(history_turns))
        else:
            messages.extend(self._history_messages(recent_messages))

        # The application-owned phase state is intentionally rendered after
        # append-only history. This keeps the stable system/tool prefix and
        # prior conversation eligible for same-phase prompt-prefix caching
        # across OpenAI-compatible, Anthropic, and Gemini-style providers.
        if agent_state:
            messages.append(self._agent_state_message(agent_state))

        if tool_context_mode == "evidence":
            projection, final_message = self._project_final_context(
                base_messages=messages,
                user_query=user_query,
                runtime_context=runtime_context,
                known_identifiers=known_identifiers,
                time_range=time_range,
                executed_tools=executed_tools,
                input_budget_tokens=input_budget_tokens,
                tool_schema_tokens=tool_schema_tokens,
            )
            messages.append(final_message)
            tokens = self._count(messages, tool_schema_tokens)
            return ContextAssembly(
                messages=messages,
                tokens_before_trim=tokens,
                tokens_after_trim=tokens,
                fits_budget=tokens <= input_budget_tokens,
                compaction_summary=conversation_summary,
                final_context_projection=projection.model_dump(mode="json"),
            )

        # The workflow decides which *complete* protocol pairs are still raw.
        # Do not create an independent compact tool state here: older tool
        # calls are represented by the same rolling session summary as history.
        del current_tool_state, retain_current_tool_pairs
        kept_event_groups = self._event_message_groups(context_events)

        messages.append(
            self._runtime_context_message(
                runtime_context=runtime_context,
                known_identifiers=known_identifiers,
                time_range=time_range,
            )
        )
        messages.append(HumanMessage(content=user_query))
        messages.extend(self._flatten(kept_event_groups))
        tokens = self._count(messages, tool_schema_tokens)
        return ContextAssembly(
            messages=messages,
            tokens_before_trim=tokens,
            tokens_after_trim=tokens,
            fits_budget=tokens <= input_budget_tokens,
            compaction_summary=conversation_summary,
        )

    @staticmethod
    def _session_memory_message(summary: str) -> HumanMessage:
        return HumanMessage(
            content=f"<session_memory>\n{summary.strip()}\n</session_memory>"
        )

    @classmethod
    def _agent_state_message(cls, state: dict[str, Any]) -> HumanMessage:
        return HumanMessage(content=cls._tagged_json_block("agent_state", state))

    @classmethod
    def _runtime_context_message(
        cls,
        *,
        runtime_context: dict[str, Any],
        known_identifiers: dict[str, Any],
        time_range: dict[str, Any],
    ) -> HumanMessage:
        payload = cls._runtime_context_payload(
            runtime_context=runtime_context,
            known_identifiers=known_identifiers,
            time_range=time_range,
        )
        return HumanMessage(content=cls._tagged_json_block("runtime_context", payload))

    @staticmethod
    def _runtime_context_payload(
        *,
        runtime_context: dict[str, Any],
        known_identifiers: dict[str, Any],
        time_range: dict[str, Any],
    ) -> dict[str, Any]:
        payload = dict(runtime_context)
        if known_identifiers:
            payload["identifiers"] = known_identifiers
        if time_range:
            payload["time_range"] = time_range
        return payload

    @staticmethod
    def _history_messages(items: Iterable[dict[str, Any]]) -> list[BaseMessage]:
        messages: list[BaseMessage] = []
        for item in items:
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            if item.get("role") == "assistant":
                messages.append(AIMessage(content=content))
            else:
                messages.append(HumanMessage(content=content))
        return messages

    @classmethod
    def _history_turn_messages(
        cls, turns: Iterable[dict[str, Any]]
    ) -> list[BaseMessage]:
        """Render durable turns without separating a tool pair from its turn."""
        messages: list[BaseMessage] = []
        for turn in turns:
            turn_messages = list(turn.get("messages") or [])
            before_assistant = [
                item for item in turn_messages if item.get("role") != "assistant"
            ]
            assistant_messages = [
                item for item in turn_messages if item.get("role") == "assistant"
            ]
            messages.extend(cls._history_messages(before_assistant))
            messages.extend(
                cls._flatten(cls._event_message_groups(turn.get("context_events") or []))
            )
            messages.extend(cls._history_messages(assistant_messages))
        return messages

    @staticmethod
    def _event_messages(events: Iterable[dict[str, Any]]) -> list[BaseMessage]:
        return ContextAssembler._flatten(ContextAssembler._event_message_groups(events))

    @staticmethod
    def _event_message_groups(events: Iterable[dict[str, Any]]) -> list[list[BaseMessage]]:
        groups: list[list[BaseMessage]] = []
        pending: dict[str, AIMessage] = {}
        for event in events:
            event_type = event.get("type")
            if event_type == "model_tool_call":
                call_id = str(event.get("call_id") or "")
                if not call_id:
                    continue
                pending[call_id] = AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": event.get("tool_name"),
                            "args": event.get("arguments") or {},
                            "id": call_id,
                        }
                    ],
                )
            elif event_type == "tool_result":
                call_id = str(event.get("call_id") or "")
                call = pending.pop(call_id, None)
                if call is None:
                    continue
                groups.append(
                    [
                        call,
                        ToolMessage(
                            content=json.dumps(
                                event.get("result") or {}, ensure_ascii=False
                            ),
                            tool_call_id=call_id,
                        ),
                    ]
                )
        return groups

    def _project_final_context(
        self,
        *,
        base_messages: list[BaseMessage],
        user_query: str,
        runtime_context: dict[str, Any],
        known_identifiers: dict[str, Any],
        time_range: dict[str, Any],
        executed_tools: list[dict[str, Any]],
        input_budget_tokens: int,
        tool_schema_tokens: int,
    ) -> tuple[FinalContextProjection, HumanMessage]:
        evidence_candidates: list[tuple[int, int, FinalEvidenceItemSchema]] = []
        status_candidates: list[FinalToolStatusSchema] = []
        seen_evidence: set[tuple[Any, ...]] = set()

        for index, item in enumerate(executed_tools):
            outcome = self._tool_outcome(item)
            evidence = self._supported_evidence_item(item, outcome=outcome)
            if evidence is not None:
                identity = (
                    tuple(evidence.source_refs),
                    tuple(evidence.key_facts[:2]),
                    evidence.tool_name,
                )
                if identity not in seen_evidence:
                    seen_evidence.add(identity)
                    evidence_candidates.append(
                        (self._evidence_score(evidence, user_query, index), index, evidence)
                    )
            if evidence is None or bool(item.get("retryable")) or outcome == "reused":
                status_candidates.append(
                    FinalToolStatusSchema(
                        tool_name=item.get("tool_name"),
                        outcome=outcome,
                        summary=self._short_text(str(item.get("summary") or ""), 240),
                        retryable=bool(item.get("retryable")),
                        missing_inputs=[
                            self._short_text(str(value), 120)
                            for value in (item.get("missing_inputs") or [])[:3]
                        ],
                    )
                )

        evidence_candidates.sort(key=lambda value: (value[0], value[1]), reverse=True)
        ranked_evidence = self._interleave_tool_types(evidence_candidates)
        kept_status = status_candidates[-8:]
        projection = FinalContextProjection(
            tool_status=kept_status,
            omitted_counts={
                "supported_evidence": len(ranked_evidence),
                "tool_status": max(0, len(status_candidates) - len(kept_status)),
            },
        )
        runtime_payload = self._runtime_context_payload(
            runtime_context=runtime_context,
            known_identifiers=known_identifiers,
            time_range=time_range,
        )

        message = self._final_context_message(projection, runtime_payload, user_query)
        while projection.tool_status and self._count(
            [*base_messages, message], tool_schema_tokens
        ) > input_budget_tokens:
            projection.tool_status.pop(0)
            projection.omitted_counts["tool_status"] += 1
            message = self._final_context_message(projection, runtime_payload, user_query)

        for evidence in ranked_evidence:
            projection.supported_evidence.append(evidence)
            candidate_message = self._final_context_message(
                projection, runtime_payload, user_query
            )
            if self._count(
                [*base_messages, candidate_message], tool_schema_tokens
            ) <= input_budget_tokens:
                message = candidate_message
                continue
            projection.supported_evidence.pop()

        projection.omitted_counts["supported_evidence"] = (
            len(ranked_evidence) - len(projection.supported_evidence)
        )
        projection.selected_source_refs = list(
            dict.fromkeys(
                source_ref
                for evidence in projection.supported_evidence
                for source_ref in evidence.source_refs
            )
        )
        projection.token_count = max(
            0,
            self._count([*base_messages, message], tool_schema_tokens)
            - self._count(base_messages, tool_schema_tokens),
        )
        message = self._final_context_message(projection, runtime_payload, user_query)
        return projection, message

    @classmethod
    def _supported_evidence_item(
        cls,
        item: dict[str, Any],
        *,
        outcome: ToolOutcome,
    ) -> FinalEvidenceItemSchema | None:
        if outcome not in {"success", "reused"}:
            return None
        refs = cls._source_refs(item)
        evidence_entries = cls._compact_evidence_entries(
            [
                *(item.get("evidence_cards") or []),
                *(item.get("key_evidence") or []),
            ]
        )
        refs = list(
            dict.fromkeys(
                [
                    *refs,
                    *[
                        str(entry["source_ref"])
                        for entry in evidence_entries
                        if entry.get("source_ref")
                    ],
                ]
            )
        )
        key_facts = [
            cls._short_text(str(fact), 220)
            for fact in (item.get("key_facts") or [])[:5]
            if str(fact).strip()
        ]
        if not refs or not (key_facts or evidence_entries):
            return None
        return FinalEvidenceItemSchema(
            tool_name=item.get("tool_name"),
            summary=cls._short_text(str(item.get("summary") or ""), 360),
            key_facts=key_facts,
            key_evidence=evidence_entries,
            source_refs=refs[:8],
        )

    @classmethod
    def has_supported_evidence(cls, items: Iterable[dict[str, Any]]) -> bool:
        return any(
            cls._supported_evidence_item(
                item,
                outcome=cls._tool_outcome(item),
            )
            is not None
            for item in items
        )

    @staticmethod
    def _interleave_tool_types(
        candidates: list[tuple[int, int, FinalEvidenceItemSchema]],
    ) -> list[FinalEvidenceItemSchema]:
        primary: list[FinalEvidenceItemSchema] = []
        remaining: list[FinalEvidenceItemSchema] = []
        seen_tools: set[str] = set()
        for _, _, evidence in candidates:
            if evidence.tool_name not in seen_tools:
                seen_tools.add(evidence.tool_name)
                primary.append(evidence)
            else:
                remaining.append(evidence)
        return [*primary, *remaining]

    @classmethod
    def _evidence_score(
        cls,
        evidence: FinalEvidenceItemSchema,
        user_query: str,
        index: int,
    ) -> int:
        query_terms = {term.lower() for term in TOKEN_PATTERN.findall(user_query)}
        serialized = json.dumps(evidence.model_dump(mode="json"), ensure_ascii=False)
        evidence_terms = {term.lower() for term in TOKEN_PATTERN.findall(serialized)}
        return (
            len(query_terms & evidence_terms) * 100
            + len(evidence.source_refs) * 10
            + len(evidence.key_facts) * 3
            + len(evidence.key_evidence) * 2
            + index
        )

    @classmethod
    def _compact_evidence_entries(
        cls, entries: Iterable[Any]
    ) -> list[dict[str, Any]]:
        allowed_keys = (
            "source_ref",
            "source_uri",
            "title",
            "claim",
            "excerpt",
            "snippet",
            "summary",
            "path",
            "line_start",
            "line_end",
            "ticketId",
            "requestId",
            "note",
        )
        compact: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            projected: dict[str, Any] = {}
            for key in allowed_keys:
                value = entry.get(key)
                if value is None or value == "":
                    continue
                projected[key] = (
                    cls._short_text(value, 320) if isinstance(value, str) else value
                )
            source_ref = projected.get("source_ref") or projected.get("source_uri")
            if source_ref:
                projected["source_ref"] = source_ref
                projected.pop("source_uri", None)
            if projected:
                compact.append(projected)
            if len(compact) >= 6:
                break
        return compact

    @staticmethod
    def _source_refs(item: dict[str, Any]) -> list[str]:
        refs: list[str] = []
        for ref in item.get("source_refs") or []:
            value = ref.get("source_ref") if isinstance(ref, dict) else ref
            if value:
                refs.append(str(value))
        return list(dict.fromkeys(refs))

    @staticmethod
    def _tool_outcome(item: dict[str, Any]) -> ToolOutcome:
        allowed = {"success", "empty", "error", "needs_input", "blocked", "reused"}
        outcome = item.get("outcome")
        if outcome in allowed:
            return cast(ToolOutcome, outcome)
        fields = item.get("structured_fields") or {}
        if item.get("reused") or fields.get("reused"):
            return "reused"
        if item.get("missing_inputs"):
            return "needs_input"
        if fields.get("executed") is False:
            return "blocked"
        if item.get("error") or fields.get("error"):
            return "error"
        if not (
            item.get("key_facts")
            or item.get("key_evidence")
            or item.get("evidence_cards")
            or item.get("source_refs")
        ):
            return "empty"
        return "success"

    @classmethod
    def _final_context_message(
        cls,
        projection: FinalContextProjection,
        runtime_payload: dict[str, Any],
        user_query: str,
    ) -> HumanMessage:
        content = "\n".join(
            [
                cls._tagged_json_block("runtime_context", runtime_payload),
                cls._tagged_json_block(
                    "supported_evidence",
                    [
                        item.model_dump(mode="json")
                        for item in projection.supported_evidence
                    ],
                ),
                cls._tagged_json_block(
                    "tool_status",
                    [item.model_dump(mode="json") for item in projection.tool_status],
                ),
                f"<user_question>\n{user_query.strip()}\n</user_question>",
            ]
        )
        return HumanMessage(content=content)

    @staticmethod
    def _flatten(groups: Iterable[list[BaseMessage]]) -> list[BaseMessage]:
        return [message for group in groups for message in group]

    @staticmethod
    def _tagged_json_block(tag: str, value: Any) -> str:
        return (
            f"<{tag}>\n"
            + json.dumps(value, ensure_ascii=False, default=str)
            + f"\n</{tag}>"
        )

    @staticmethod
    def _short_text(value: str, limit: int) -> str:
        text = re.sub(r"\s+", " ", value).strip()
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    @classmethod
    def text_token_count(cls, text: str) -> int:
        return len(TOKEN_PATTERN.findall(text))

    @classmethod
    def trim_text_to_tokens(cls, text: str, maximum: int) -> str:
        if maximum <= 0:
            return ""
        tokens = TOKEN_PATTERN.findall(text)
        if len(tokens) <= maximum:
            return text.strip()
        return "".join(tokens[:maximum]).strip()

    def _count(self, messages: list[BaseMessage], tool_schema_tokens: int) -> int:
        return self._token_counter(messages) + tool_schema_tokens

    @staticmethod
    def _fallback_token_count(messages: list[BaseMessage]) -> int:
        serialized = "\n".join(
            json.dumps(message.model_dump(mode="json"), ensure_ascii=False, default=str)
            for message in messages
        )
        return max(1, len(TOKEN_PATTERN.findall(serialized)))
