from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from .context_builder import ContextBuilder
from .context_pruner import ContextPruner
from .models import Message, TaskState, ToolResult
from .token_report import write_report


def _read_input(path: Path) -> Dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    required = {"current_text", "history", "turn"}
    missing = required - raw.keys()
    if missing:
        raise ValueError("实测记录缺少字段: " + ", ".join(sorted(missing)))
    return raw


def _context_parts(raw: Dict[str, Any]) -> tuple[TaskState, List[Message], List[ToolResult]]:
    raw_state = raw.get("task_state", {})
    state = TaskState(
        task=raw_state.get("task"),
        status=raw_state.get("status"),
        confirmed_resource_id=raw_state.get("confirmed_resource_id"),
        missing_fields=list(raw_state.get("missing_fields", [])),
        confirmed_facts=dict(raw_state.get("confirmed_facts", {})),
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
    return state, history, tools


def main() -> None:
    parser = argparse.ArgumentParser(description="Build contexts from a user-provided sanitized session record.")
    subparsers = parser.add_subparsers(dest="lesson", required=True)
    for lesson in ("lesson07", "lesson08"):
        command = subparsers.add_parser(lesson)
        command.add_argument("--input", type=Path, required=True)
        if lesson == "lesson08":
            command.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    raw = _read_input(args.input)
    state, history, tools = _context_parts(raw)
    builder = ContextBuilder()
    baseline = {
        "current_text": raw["current_text"],
        "task_state": raw.get("task_state", {}),
        "key_history": raw["history"],
        "tool_results": raw.get("tool_results", []),
    }
    if args.lesson == "lesson07":
        context = builder.build(raw["current_text"], state, history, tools, int(raw["turn"]))
        print(json.dumps(context, ensure_ascii=False, indent=2))
        return

    pruned = ContextPruner(builder).prune(raw["current_text"], state, history, tools, int(raw["turn"]))
    report = write_report(
        args.report,
        baseline,
        pruned,
        observed_usage=raw.get("observed_usage"),
        pricing=raw.get("pricing"),
        acceptance=raw.get("acceptance"),
    )
    print(json.dumps({key: report[key] for key in ("baseline", "pruned", "saved_tokens", "saved_percent")}, ensure_ascii=False, indent=2))
