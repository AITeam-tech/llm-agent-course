from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from .context_builder import ContextBuilder
from .context_pruner import ContextPruner
from .models import ContextConflict, Message, TaskState, ToolResult
from .token_report import write_report


def _read_input(path: Path) -> Dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    required = {"current_text", "history", "turn"}
    missing = required - raw.keys()
    if missing:
        raise ValueError("实测记录缺少字段: " + ", ".join(sorted(missing)))
    return raw


def _context_parts(
    raw: Dict[str, Any],
) -> tuple[TaskState, List[Message], List[ToolResult], List[ContextConflict]]:
    raw_state = raw.get("task_state", {})
    state = TaskState(
        task=raw_state.get("task"),
        status=raw_state.get("status"),
        confirmed_resource_id=raw_state.get("confirmed_resource_id"),
        missing_fields=list(raw_state.get("missing_fields", [])),
        confirmed_facts=dict(raw_state.get("confirmed_facts", {})),
        candidate_resource_id=raw_state.get("candidate_resource_id"),
        candidate_turn=raw_state.get("candidate_turn"),
        focus_resource_id=raw_state.get("focus_resource_id"),
        focus_turn=raw_state.get("focus_turn"),
        pending_action=raw_state.get("pending_action"),
        pending_action_resource_id=raw_state.get("pending_action_resource_id"),
        last_updated_turn=raw_state.get("last_updated_turn"),
    )
    history = [
        Message(
            item["role"],
            item["content"],
            int(item.get("turn", index)),
            item.get("relevance"),
        )
        for index, item in enumerate(raw["history"], start=1)
    ]
    tools = [
        ToolResult(
            tool_name=item["tool_name"],
            resource_id=item["resource_id"],
            payload=dict(item["payload"]),
            obtained_turn=int(item["obtained_turn"]),
            expires_after_turn=item.get("expires_after_turn"),
            source=str(item.get("source", "host")),
            relevance=item.get("relevance"),
        )
        for item in raw.get("tool_results", [])
    ]
    conflicts = [
        ContextConflict(
            field=item["field"],
            trusted_value=item["trusted_value"],
            incoming_value=item["incoming_value"],
            reason=item["reason"],
        )
        for item in raw.get("conflicts", [])
    ]
    return state, history, tools, conflicts


def main() -> None:
    parser = argparse.ArgumentParser(description="Build contexts from a user-provided sanitized session record.")
    subparsers = parser.add_subparsers(dest="lesson", required=True)
    for lesson in ("lesson07", "lesson08"):
        command = subparsers.add_parser(lesson)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--history-limit", type=int, default=8)
        if lesson == "lesson08":
            command.add_argument("--report", type=Path, required=True)
            command.add_argument("--recent-window", type=int, default=4)
    args = parser.parse_args()

    raw = _read_input(args.input)
    state, history, tools, conflicts = _context_parts(raw)
    system_rules = str(raw.get("system_rules", ""))
    builder = ContextBuilder(history_limit=args.history_limit)
    raw_messages = builder.raw_messages(history, raw["current_text"], system_rules)
    context = builder.build(
        raw["current_text"], state, history, tools, int(raw["turn"]), system_rules, conflicts
    )
    context_messages = builder.to_model_messages(context)
    if args.lesson == "lesson07":
        print(
            json.dumps(
                {
                    "raw_messages": raw_messages,
                    "context_messages": context_messages,
                    "context_snapshot": context,
                    "comparison": {
                        "raw_message_count": len(raw_messages),
                        "context_message_count": len(context_messages),
                        "raw_characters": sum(len(item["content"]) for item in raw_messages),
                        "context_characters": sum(len(item["content"]) for item in context_messages),
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    pruned_messages, pruned = ContextPruner(builder, recent_window=args.recent_window).prune_messages(
        raw["current_text"], state, history, tools, int(raw["turn"]), system_rules, conflicts
    )
    report = write_report(
        args.report,
        {"messages": raw_messages},
        {"messages": context_messages, "snapshot": context},
        {"messages": pruned_messages, "snapshot": pruned},
        pruned,
        observed_usage=raw.get("observed_usage"),
        pricing=raw.get("pricing"),
        acceptance=raw.get("acceptance"),
    )
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "raw",
                    "context",
                    "pruned",
                    "raw_to_context_saved_tokens",
                    "context_to_pruned_saved_tokens",
                )
            },
            ensure_ascii=False,
            indent=2,
        )
    )
