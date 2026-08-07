from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest

from tech_support_agent.config import Settings
from tech_support_agent.evaluate_agent import (
    EvalCase,
    EvalError,
    EvalExpected,
    EvalSeed,
    EvalServiceRequest,
    EvalTicket,
    MiningDecision,
    MiningDraft,
    TrialResult,
    _validate_mined_case,
    _workspace_from_baseline,
    compare_with_baseline,
    grade_trial,
    load_prepared_baseline,
    mine_failures,
    prepare_environment,
    run_evaluation,
)
from tech_support_agent.llm import ModelTurn
from tech_support_agent.schemas import FinalAnswerDraftSchema, ManagerDecisionSchema
from tech_support_agent.workflow import AgentWorkflow


class EvalWorkflowLLM:
    """A local model double that still drives the production workflow and tools."""

    enabled = True

    def __init__(self, settings: Settings):
        self.settings = settings
        self.manager_contexts: list[dict[str, Any]] = []
        self.final_contexts: list[dict[str, Any]] = []

    def run_manager_turn(self, **context: Any) -> ManagerDecisionSchema:
        self.manager_contexts.append(context)
        tool_names = [item["tool_name"] for item in context["executed_tools"]]
        if not tool_names:
            decision = ManagerDecisionSchema(
                action="call_tool",
                rationale="读取工单上下文。",
                tool_name="get_business_context",
                tool_arguments={"ticketId": "EVAL-TK1001", "purpose": "定位未分派原因"},
                tool_call_id=f"call-{len(self.manager_contexts)}",
            )
        else:
            decision = ManagerDecisionSchema(
                action="finish",
                rationale="工具证据已经足够。",
            )
        return ModelTurn(
            decision=decision,
            model_calls=[
                {
                    "purpose": "manager",
                    "status": "succeeded",
                    "model_name": "test-model",
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                    "latency_ms": 2,
                }
            ],
            context_events=(
                [
                    {
                        "type": "model_tool_call",
                        "call_id": decision.tool_call_id,
                        "tool_name": decision.tool_name,
                        "arguments": decision.tool_arguments,
                    }
                ]
                if decision.action == "call_tool"
                else []
            ),
            continuation_artifact={},
            reasoning_items=[],
        )

    def run_final_turn(self, **context: Any) -> ManagerDecisionSchema:
        self.final_contexts.append(context)
        decision = ManagerDecisionSchema(
            action="finish",
            rationale="整理经过证据支持的答复。",
            final_answer=FinalAnswerDraftSchema(
                intent_type="rule_explanation",
                facts=["设备授权缺失导致自动任务分派暂停。"],
                inferences=[],
                open_questions=[],
                next_steps=["补齐设备授权后重试分派。"],
                answer_text="EVAL-TK1001 未自动分派的原因是设备授权缺失。",
            ),
        )
        return ModelTurn(
            decision=decision,
            model_calls=[
                {
                    "purpose": "final",
                    "status": "succeeded",
                    "model_name": "test-model",
                    "usage": {"input_tokens": 8, "output_tokens": 6},
                    "latency_ms": 1,
                }
            ],
            context_events=[],
            continuation_artifact={},
            reasoning_items=[],
        )


def _judge(*_: Any) -> dict[str, Any]:
    return {
        "status": "scored",
        "correctness": 5,
        "groundedness": 5,
        "helpfulness": 4,
        "citation_quality": 5,
        "rationale": "本地确定性评审。",
    }


def test_tool_catalog_scope_leaves_production_default_unchanged(app_settings):
    workflow = object.__new__(AgentWorkflow)
    workflow.settings = app_settings
    workflow.log_mcp_service = SimpleNamespace(enabled=True)
    workflow.enabled_tool_names = None

    production_tools = {item["name"] for item in workflow._tool_catalog()}

    workflow.enabled_tool_names = frozenset({"get_business_context", "read_code"})
    scoped_tools = {item["name"] for item in workflow._tool_catalog()}

    assert {"search_knowledge", "query_logs", "get_business_context"} <= production_tools
    assert scoped_tools == {"get_business_context", "read_code"}


def test_prepared_baseline_and_trial_workspaces_are_isolated(app_settings, tmp_path: Path):
    root = tmp_path / "eval"
    baseline = prepare_environment(app_settings, eval_root=root)
    prepare_environment(app_settings, eval_root=root, force=True)
    verified = load_prepared_baseline(root)

    first = _workspace_from_baseline(verified, root)
    second = _workspace_from_baseline(verified, root)
    try:
        with sqlite3.connect(first / "agent.db") as connection:
            connection.execute("CREATE TABLE trial_only (id INTEGER PRIMARY KEY)")
        (first / "code_root" / "only-first.txt").write_text("isolated", encoding="utf-8")

        with sqlite3.connect(second / "agent.db") as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}

        assert baseline.root != first
        assert "trial_only" not in tables
        assert not (second / "code_root" / "only-first.txt").exists()
        assert (baseline.root / "agent.db").stat().st_mode & 0o222 == 0
        assert not (baseline.root / "agent.db-wal").exists()
        assert not (baseline.root / "checkpoints.db-wal").exists()
    finally:
        import shutil

        shutil.rmtree(first)
        shutil.rmtree(second)


def test_run_evaluation_uses_real_workflow_with_clean_multiturn_history(
    app_settings,
    tmp_path: Path,
):
    root = tmp_path / "eval"
    prepare_environment(app_settings, eval_root=root)
    captured: list[EvalWorkflowLLM] = []

    def factory(settings: Settings) -> EvalWorkflowLLM:
        llm = EvalWorkflowLLM(settings)
        captured.append(llm)
        return llm

    case_directory = tmp_path / "cases"
    case_directory.mkdir()
    (case_directory / "history.yaml").write_text(
        """
schema_version: 1
case_id: history-tool-context
origin: initial
turns:
  - user_query: 为什么 EVAL-TK1001 没有自动分派？
    identifiers:
      ticketId: EVAL-TK1001
  - user_query: 刚才该工单未分派的原因是什么？
expected:
  required_tools: [get_business_context]
  required_facts: [设备授权]
  citation_required: true
  max_steps: 8
  max_tool_calls: 4
""".strip(),
        encoding="utf-8",
    )

    report = run_evaluation(
        app_settings,
        eval_root=root,
        case_directories=[case_directory],
        selected_case_ids=["history-tool-context"],
        llm_factory=factory,
        judge_runner=_judge,
    )

    assert report["metrics"]["hard_gate"] == {"passed": 1, "total": 1, "pass_rate": 1.0}
    assert len(captured) == 1
    second_turn_context = captured[0].manager_contexts[2]
    history = second_turn_context["history_turns"]
    assert history[0]["context_events"][0]["type"] == "model_tool_call"
    assert history[0]["context_events"][1]["type"] == "tool_result"
    assert "traces" not in report["results"][0]
    assert report["results"][0]["judge"]["status"] == "scored"


def test_baseline_comparison_warns_but_keeps_comparison_non_blocking():
    fingerprint = {"case_set_sha256": "same"}
    baseline = {
        "fingerprint": fingerprint,
        "metrics": {
            "hard_gate": {"pass_rate": 1.0},
            "latency_ms": {"end_to_end": {"p95": 100}, "model": {"p95": 50}},
            "tokens": {"total": {"p95": 100}},
            "cost_usd": {"p95": 0.1},
        },
    }
    report = {
        "fingerprint": fingerprint,
        "metrics": {
            "hard_gate": {"pass_rate": 0.8},
            "latency_ms": {"end_to_end": {"p95": 130}, "model": {"p95": 70}},
            "tokens": {"total": {"p95": 130}},
            "cost_usd": {"p95": 0.13},
        },
    }

    comparison = compare_with_baseline(report, baseline)

    assert comparison["status"] == "compared"
    assert {item["metric"] for item in comparison["warnings"]} == {
        "hard_gate.pass_rate",
        "latency_ms.end_to_end.p95",
        "latency_ms.model.p95",
        "tokens.total.p95",
        "cost_usd.p95",
    }


def test_grader_allows_explicit_normal_terminal_tag_and_alternative_fact():
    case = EvalCase(
        case_id="normal-empty-terminal",
        turns=[{"user_query": "查询 EVAL-TK404"}],
        expected=EvalExpected(
            required_tools=["get_business_context"],
            required_fact_any_of=[["未查到", "未找到"]],
            allowed_failure_tags=["domain_context_missing"],
        ),
    )
    trace = {
        "failure_tag": "domain_context_missing",
        "tool_calls": [{"tool_name": "get_business_context"}],
        "node_transitions": [],
        "final_answer": {"answer_text": "未找到 EVAL-TK404 对应的工单。"},
    }

    checks = grade_trial(case, [trace])

    assert all(check["passed"] for check in checks)


def test_mined_case_rejects_out_of_scope_tool():
    decision = MiningDecision(
        decision="promote",
        failure_type="retrieval",
        confidence=0.9,
        rationale="不应进入当前评测范围。",
        draft=MiningDraft(
            user_query="查询 EVAL-TK1001",
            expected=EvalExpected(required_tools=["search_knowledge"]),
        ),
    )

    with pytest.raises(EvalError, match="outside eval scope"):
        _validate_mined_case(decision, trace_hash="0123456789abcdef")


def test_mine_failures_redacts_input_promotes_supported_case_and_rejects_logs(
    app_settings,
    tmp_path: Path,
):
    root = tmp_path / "eval"
    prepare_environment(app_settings, eval_root=root)
    source = tmp_path / "source-traces.db"
    with sqlite3.connect(source) as connection:
        connection.execute(
            """
            CREATE TABLE trace_logs (
                trace_id TEXT PRIMARY KEY,
                user_query TEXT,
                failure_tag TEXT,
                latency_ms INTEGER,
                tool_calls TEXT,
                node_transitions TEXT,
                token_usage TEXT,
                model_calls TEXT,
                final_answer TEXT,
                created_at TEXT
            )
            """
        )
        connection.execute(
            "INSERT INTO trace_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "trace-supported",
                "请排查 alice@example.com 的 EVAL-TK1001 未分派原因",
                "final_answer_unavailable",
                20,
                json.dumps([{"tool_name": "get_business_context", "outcome": "success"}]),
                "[]",
                json.dumps({"total_tokens": 20}),
                "[]",
                json.dumps({"answer_text": "回答", "citations": []}),
                "2026-01-01T00:00:00+00:00",
            ),
        )
        connection.execute(
            "INSERT INTO trace_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "trace-logs",
                "查询日志",
                "tool_error",
                20,
                json.dumps([{"tool_name": "query_logs", "outcome": "error"}]),
                "[]",
                json.dumps({"total_tokens": 20}),
                "[]",
                json.dumps({"answer_text": "回答", "citations": []}),
                "2026-01-02T00:00:00+00:00",
            ),
        )

    received_payloads: list[dict[str, Any]] = []

    def miner(_: Settings, __: str, payload: dict[str, Any]) -> MiningDecision:
        received_payloads.append(payload)
        return MiningDecision(
            decision="promote",
            failure_type="missing_business_context",
            confidence=0.91,
            rationale="可用合成工单重建。",
            evidence=["业务上下文未被正确使用。"],
            draft=MiningDraft(
                user_query="为什么 EVAL-TK1002 没有自动分派？",
                expected=EvalExpected(
                    required_tools=["get_business_context"],
                    required_facts=["设备授权"],
                    citation_required=True,
                ),
                seed=EvalSeed(
                    service_requests=[EvalServiceRequest(request_id="EVAL-SR1002")],
                    tickets=[EvalTicket(ticket_id="EVAL-TK1002", request_id="EVAL-SR1002")],
                ),
            ),
        )

    report = mine_failures(
        app_settings,
        source_sqlite=source,
        eval_root=root,
        miner_runner=miner,
    )

    assert received_payloads[0]["user_query"] == "请排查 [REDACTED] 的 EVAL-TK1001 未分派原因"
    statuses = {item["status"] for item in report["outcomes"]}
    assert statuses == {"promoted", "unsupported"}
    promoted = next(item for item in report["outcomes"] if item["status"] == "promoted")
    generated = root / "generated-cases" / f"{promoted['case_id']}.yaml"
    assert generated.is_file()
    assert "alice@example.com" not in generated.read_text(encoding="utf-8")
