from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import asyncio
from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace
from typing import Iterator

from fastapi.testclient import TestClient
from langgraph.errors import GraphRecursionError
from sqlalchemy import text

from tech_support_agent.app import _detach_stream_events, create_app
from tech_support_agent.config import Settings
from tech_support_agent.knowledge import KnowledgeService
from tech_support_agent.context import ContextAssembler
from tech_support_agent.rag_models import RagModelUnavailableError
from tech_support_agent.rag_models import LocalRagModels
from tech_support_agent.db import create_sqlite_engine
from tech_support_agent.llm import ContextSummaryTurn, ManagerModelGateway, ModelTurn
from tech_support_agent.log_mcp import (
    CodexMCPToolClient,
    LogMCPService,
    MCPServerConfig,
    _infer_level,
)
from tech_support_agent.migrations import upgrade_schema
from tech_support_agent.schemas import (
    FinalAnswerDraftSchema,
    ManagerDecisionSchema,
    SourceReference,
)
from tech_support_agent.workflow import AgentWorkflow


def test_settings_expands_environment_configuration():

    settings = Settings.from_yaml(base_dir=Path(__file__).resolve().parents[1])

    assert settings.llm.profile_id == "default"
    assert settings.llm.model_id == "test-model"
    assert settings.llm.base_url == "https://example.test/v1"
    assert settings.default_log_project == "demo-log-project"
    assert settings.log_mcp_server_name == "test-log-mcp"
    assert settings.project_log_configs["demo-project"].logstores == (
        "demo-service",
        "demo-service-mq",
        "demo-service-schedule",
    )
    assert settings.autonomous_agent_max_calls_per_tool == 200


def test_log_level_prefers_standard_prefix_over_incidental_error_text():
    message = "[INFO ] job error counter updated successfully"

    assert _infer_level({}, message) == "INFO"


def test_log_search_filters_hits_by_requested_level(monkeypatch):
    service = object.__new__(LogMCPService)
    service.client = object()
    observed_limits: list[int] = []

    monkeypatch.setattr(service, "_query_total", lambda **kwargs: 2)

    def fake_query_logs(**kwargs):
        observed_limits.append(kwargs["limit"])
        return [
            {"content": "[INFO ] error counter updated", "__time__": "1783800000"},
            {"content": "[ERROR] actual failure", "__time__": "1783800001"},
        ]

    monkeypatch.setattr(service, "_query_logs", fake_query_logs)
    now = datetime.now(UTC)
    result = service.search_logs(
        region_id="test-region",
        project="demo-log-project",
        logstores=["test-logstore"],
        query_plan_id="test",
        query_phrases=["ERROR"],
        start=now - timedelta(hours=1),
        end=now,
        ticket_id=None,
        request_id=None,
        limit=1,
        required_level="ERROR",
    )

    assert observed_limits == [5]
    assert [hit.level for hit in result.hits] == ["ERROR"]


def test_log_mcp_can_be_disabled_without_creating_a_client(app_settings):
    disabled_settings = app_settings.with_overrides(
        log_mcp_enabled=False,
        log_mcp_url=None,
    )

    service = LogMCPService(disabled_settings)

    assert service.enabled is False
    assert service.client is None


def test_log_search_uses_requested_window_before_fallback_windows():
    end = datetime.now(UTC)
    start = end - timedelta(hours=6)

    windows = LogMCPService._candidate_windows(start, end)

    assert windows[0] == (str(int(start.timestamp())), str(int(end.timestamp())))


def test_controlled_stop_keeps_first_successful_log_result_as_primary_evidence():
    workflow = object.__new__(AgentWorkflow)
    state = {
        "tool_calls": [
            {
                "tool_name": "query_logs",
                "structured_fields": {
                    "returned_row_count": 5,
                    "error_groups": [{"level": "ERROR", "count": 5}],
                },
                "key_evidence": [],
            },
            {
                "tool_name": "query_logs",
                "structured_fields": {
                    "returned_row_count": 1,
                    "error_groups": [{"level": "ERROR", "count": 1}],
                },
                "key_evidence": [],
            },
        ]
    }

    facts = workflow._collect_controlled_stop_facts(state)

    assert "日志查询实际返回 5 条记录。" in facts
    assert "日志查询实际返回 1 条记录。" not in facts


def test_tool_call_limit_returns_feedback_for_an_alternative_manager_choice(app_settings):
    workflow = object.__new__(AgentWorkflow)
    workflow.settings = app_settings.with_overrides(
        autonomous_agent_max_calls_per_tool=1
    )
    state = {
        "manager_decision": ManagerDecisionSchema(
            action="call_tool",
            rationale="尝试重复检索。",
            tool_name="search_knowledge",
            tool_arguments={"query": "deadlock"},
        ).model_dump(mode="json"),
        "tool_calls": [{"tool_name": "search_knowledge"}],
    }

    update = workflow.tool_executor_node(state)

    blocked_call = update["tool_calls"][0]
    assert blocked_call["structured_fields"]["executed"] is False
    assert blocked_call["compression_reason"] == "tool_call_limit_reached"


def test_rejected_repeated_tool_call_safely_finalizes_the_loop():
    workflow = object.__new__(AgentWorkflow)
    state = {
        "tool_calls": [
            {
                "tool_name": "read_code",
                "structured_fields": {"executed": False},
            }
        ]
    }

    assert workflow.route_after_tool(state) == "finalize_answer"


def test_rejected_repeated_tool_call_uses_final_agent_when_evidence_exists():
    class EnabledLLM:
        enabled = True

    workflow = object.__new__(AgentWorkflow)
    workflow.llm_service = EnabledLLM()
    state = {
        "tool_calls": [
            {
                "tool_name": "get_business_context",
                "outcome": "success",
                "summary": "已查到工单状态。",
                "key_facts": ["工单处于待任务分派状态。"],
                "source_refs": [
                    {
                        "source_type": "domain",
                        "source_ref": "/api/v1/domain/tickets/TK1001",
                        "title": "工单详情",
                    }
                ],
            },
            {
                "tool_name": "read_code",
                "outcome": "blocked",
                "summary": "该工具已达到本轮调用上限。",
                "structured_fields": {"executed": False},
            },
        ]
    }

    assert workflow.route_after_tool(state) == "final_answer_agent"


def test_graph_recursion_limit_tracks_agent_budget(app_settings):
    workflow = object.__new__(AgentWorkflow)
    workflow.settings = app_settings.with_overrides(
        autonomous_agent_max_steps=9,
        max_final_evidence_handoffs=2,
    )

    config = workflow._graph_config("thread-budget", "request-budget")

    assert config["recursion_limit"] == 30
    assert config["configurable"]["thread_id"] == "thread-budget::request-budget"


def test_manager_budget_exhaustion_finishes_without_manager_unavailable(app_settings):
    class EnabledLLM:
        enabled = True

        def run_manager_turn(self, **context):  # pragma: no cover
            raise AssertionError("budget exhaustion must not call the model")

    workflow = object.__new__(AgentWorkflow)
    workflow.settings = app_settings.with_overrides(autonomous_agent_max_steps=1)
    workflow.llm_service = EnabledLLM()
    state = {
        "model_profile": app_settings.llm.profile_id,
        "user_query": "TK1001 为什么没有任务分派？",
        "project_context": app_settings.default_project_key,
        "runtime_context": {},
        "context_summary": "",
        "recent_messages": [],
        "known_identifiers": {},
        "time_range": {},
        "context_events": [],
        "tool_calls": [
            {
                "tool_name": "get_business_context",
                "outcome": "success",
                "summary": "已查到工单状态。",
                "key_facts": ["工单处于待任务分派状态。"],
                "source_refs": [
                    {
                        "source_type": "domain",
                        "source_ref": "/api/v1/domain/tickets/TK1001",
                        "title": "工单详情",
                    }
                ],
                "structured_fields": {"executed": True},
            }
        ],
        "autonomy_state": {"step_index": 1, "max_steps": 1},
        "failure_tag": None,
        "provider_continuation_artifact": {},
    }

    update = workflow.manager_agent_node(state)

    decision = ManagerDecisionSchema.model_validate(update["manager_decision"])
    assert decision.action == "finish"
    assert update["failure_tag"] is None
    assert update["node_transitions"][0]["payload"]["budget_exhausted"] is True
    assert workflow.route_after_manager({**state, **update}) == "final_answer_agent"


def test_knowledge_chat_prefers_knowledge_search(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-knowledge-1",
            "user_query": "日志查询为什么必须带时间范围？",
            "display_options": {"show_thinking": True},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["intent_type"] == "knowledge_qa"
    assert (
        payload["reasoning_view"]["provider"]
        == client.app.state.workflow.settings.llm.model_vendor
    )
    assert any("时间范围" in fact for fact in payload["facts"])
    assert payload["citations"][0]["source_type"] == "knowledge"
    trace = client.get(f"/api/v1/traces/{payload['trace_id']}").json()
    knowledge_call = next(
        tool_call
        for tool_call in trace["tool_calls"]
        if tool_call["tool_name"] == "search_knowledge"
    )
    assert knowledge_call["structured_fields"]["retrieval_mode"] == "hybrid_reranked"
    assert knowledge_call["source_refs"][0]["source_ref"].startswith("seed://")


def test_rule_explanation_returns_business_and_code_evidence(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-rule-1",
            "user_query": "为什么 工单 TK1001 没有任务分派？",
            "display_options": {"show_thinking": True},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["intent_type"] == "rule_explanation"
    assert any("工单 TK1001" in fact for fact in payload["facts"])
    assert any("规则阻断" in item for item in payload["inferences"])
    source_types = {citation["source_type"] for citation in payload["citations"]}
    assert {"domain", "code"} <= source_types


def test_missing_identifier_triggers_clarification_tool(client):
    response = client.post(
        "/api/v1/chat",
        json={"request_id": "req-clarify-1", "user_query": "为什么没有任务分派？"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["intent_type"] == "unknown"
    assert payload["open_questions"] == ["ticketId/requestId"]
    assert payload["answer_text"] == "请提供需要查询的工单或服务请求标识。"

    trace = client.get(f"/api/v1/traces/{payload['trace_id']}")
    assert trace.status_code == 200
    assert trace.json()["tool_calls"][-1]["tool_name"] == "ask_user_clarification"


def test_streaming_chat_emits_expected_events(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-stream-1",
            "user_query": "排查 工单 TK1002 任务失败原因",
            "stream": True,
            "display_options": {"show_thinking": True},
        },
    )

    assert response.status_code == 200
    events = [
        line.removeprefix("event: ")
        for line in response.text.splitlines()
        if line.startswith("event: ")
    ]
    assert events[0] == "session_started"
    assert "tool_status" in events
    assert "delta" in events
    assert events[-1] == "completed"


def test_runtime_config_exposes_yaml_stream_endpoint(client, app_settings):
    response = client.get("/api/v1/runtime-config")

    assert response.status_code == 200
    assert response.json() == {
        "chat_stream_base_url": app_settings.frontend_api_base_url,
    }


def test_startup_marks_abandoned_requests_as_interrupted(app_settings):
    first_app = create_app(app_settings)
    with TestClient(first_app) as first_client:
        repository = first_client.app.state.repository
        repository.register_request_start(
            thread_id="thread-abandoned",
            request_id="req-abandoned",
            payload_hash="hash",
            trace_id="trace-abandoned",
        )

    restarted_app = create_app(app_settings)
    with TestClient(restarted_app) as restarted_client:
        record = restarted_client.app.state.repository.get_request_record(
            "thread-abandoned",
            "req-abandoned",
        )

    assert record is not None
    assert record.status == "interrupted"


def test_streaming_tool_status_includes_structured_args_and_result(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-stream-tool-status-1",
            "user_query": "排查 工单 TK1002 任务失败原因",
            "stream": True,
            "display_options": {"show_thinking": True},
        },
    )

    assert response.status_code == 200
    lines = response.text.splitlines()
    for index, line in enumerate(lines):
        if line == "event: tool_status":
            payload = json.loads(lines[index + 2].removeprefix("data: ").strip())
            assert payload["tool_name"] in {
                "read_code",
                "get_business_context",
                "query_logs",
                "search_knowledge",
                "ask_user_clarification",
            }
            assert "summary" in payload
            assert "args" in payload
            assert "result" in payload
            assert payload["result"]["summary"] == payload["summary"]
            break
    else:
        raise AssertionError("tool_status event not found")


def test_streaming_chat_uses_stream_execution_path(app_settings):
    class FakeWorkflow:
        def execute_chat(self, chat_request):
            raise AssertionError("stream requests should not call execute_chat")

        def stream_chat_events(
            self, chat_request
        ) -> tuple[str, Iterator[tuple[str, dict[str, object]]]]:
            def events():
                yield (
                    "session_started",
                    {
                        "thread_id": "thread-stream-path",
                        "request_id": chat_request.request_id,
                        "trace_id": "trace-stream-path",
                    },
                )
                yield ("delta", {"text": "流式首包"})
                yield (
                    "completed",
                    {
                        "thread_id": "thread-stream-path",
                        "request_id": chat_request.request_id,
                        "trace_id": "trace-stream-path",
                        "intent_type": "knowledge_qa",
                        "status": "completed",
                    },
                )

            return "thread-stream-path", events()

    app = create_app(app_settings)
    with TestClient(app) as client:
        client.app.state.workflow = FakeWorkflow()
        response = client.post(
            "/api/v1/chat",
            headers={"Accept": "text/event-stream"},
            json={
                "request_id": "req-stream-path",
                "user_query": "测试流式路径",
                "stream": True,
            },
        )

    assert response.status_code == 200
    assert "event: session_started" in response.text
    assert 'data: {"text": "流式首包"' in response.text
    assert "event: completed" in response.text


def test_streaming_graph_failure_still_completes_and_persists_trace(client, monkeypatch):
    workflow = client.app.state.workflow

    def fail_stream(*args, **kwargs):
        raise RuntimeError("graph failed")
        yield  # pragma: no cover

    monkeypatch.setattr(workflow.graph, "stream", fail_stream)
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-stream-graph-failure",
            "user_query": "查询最近5条错误日志",
            "stream": True,
        },
    )

    assert response.status_code == 200
    assert "event: completed" in response.text
    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    completed = payloads[-1]
    trace = client.get(f"/api/v1/traces/{completed['trace_id']}")
    assert trace.status_code == 200
    assert trace.json()["failure_tag"] == "agent_execution_failed"


def test_streaming_graph_recursion_failure_uses_specific_failure_tag(client, monkeypatch):
    workflow = client.app.state.workflow

    def fail_stream(*args, **kwargs):
        raise GraphRecursionError("recursion budget exhausted")
        yield  # pragma: no cover

    monkeypatch.setattr(workflow.graph, "stream", fail_stream)
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-stream-graph-recursion",
            "user_query": "查询最近5条错误日志",
            "stream": True,
        },
    )

    assert response.status_code == 200
    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    trace = client.get(f"/api/v1/traces/{payloads[-1]['trace_id']}").json()
    assert trace["failure_tag"] == "graph_recursion_limit_reached"
    assert any(
        event["detail"] == "graph_recursion_limit_reached"
        for event in trace["middleware_events"]
    )


def test_detached_stream_keeps_producing_after_consumer_closes():
    from threading import Event

    release_source = Event()
    source_finished = Event()

    def source_events():
        yield "session_started", {"thread_id": "thread-detached"}
        release_source.wait(timeout=1)
        source_finished.set()
        yield "completed", {"thread_id": "thread-detached"}

    events = _detach_stream_events(source_events())
    assert next(events) == ("session_started", {"thread_id": "thread-detached"})
    events.close()
    release_source.set()
    assert source_finished.wait(timeout=1)


def test_idempotent_request_does_not_duplicate_messages(client):
    request_payload = {
        "thread_id": "thread-fixed-idem",
        "request_id": "req-idem-1",
        "user_query": "为什么 工单 TK1001 没有任务分派？",
    }

    first = client.post("/api/v1/chat", json=request_payload)
    second = client.post("/api/v1/chat", json=request_payload)
    detail = client.get("/api/v1/conversations/thread-fixed-idem")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["trace_id"] == second.json()["trace_id"]
    assert len(detail.json()["messages"]) == 2


def test_trace_and_replay_endpoints(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-trace-1",
            "user_query": "排查 工单 TK1002 任务失败原因",
        },
    )
    trace_id = response.json()["trace_id"]

    trace = client.get(f"/api/v1/traces/{trace_id}")
    replay = client.post(f"/api/v1/traces/{trace_id}/replay")

    assert trace.status_code == 200
    assert replay.status_code == 200
    assert trace.json()["tool_calls"]
    assert replay.json()["comparisons"]
    assert trace.json()["checkpoint_info"]["checkpoint_available"] is True
    assert (
        trace.json()["model_profile"]
        == client.app.state.workflow.settings.llm.profile_id
    )
    assert trace.json()["token_usage"]["model_call_count"] == 0
    assert "estimated_prompt_tokens" not in trace.json()["token_usage"]


def test_recent_error_logs_are_really_queried_and_limited_to_five(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-log-guided-1",
            "user_query": "查询最近5条错误日志，并分析原因。",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert any("TASK_TIMEOUT" in fact for fact in payload["facts"])

    trace = client.get(f"/api/v1/traces/{payload['trace_id']}")
    assert trace.status_code == 200
    log_call = next(
        tool_call for tool_call in trace.json()["tool_calls"] if tool_call["tool_name"] == "query_logs"
    )
    structured = log_call["structured_fields"]

    assert structured["requested_filters"]["level"] == "ERROR"
    assert structured["requested_filters"]["limit"] == 5
    assert structured["returned_row_count"] == 5
    assert len(log_call["key_evidence"]) == 5


def test_manager_loop_replaces_fixed_front_routing(client):
    response = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-manager-loop-1",
            "user_query": "排查 工单 TK1002 任务失败原因",
        },
    )

    assert response.status_code == 200
    trace_id = response.json()["trace_id"]
    trace = client.get(f"/api/v1/traces/{trace_id}")

    assert trace.status_code == 200
    payload = trace.json()
    planner_steps = [
        transition for transition in payload["node_transitions"] if transition["node"] == "manager_agent"
    ]
    tool_names = [tool_call["tool_name"] for tool_call in payload["tool_calls"]]
    node_names = {transition["node"] for transition in payload["node_transitions"]}

    assert len(planner_steps) >= 3
    assert tool_names == ["query_logs", "grep_code", "read_code"]
    assert all(step["payload"]["used_llm_manager"] for step in planner_steps)
    assert {"prepare_context", "manager_agent", "tool_executor", "finalize_answer"} <= node_names
    assert not {"intent_router", "identifier_extractor", "clarification_gate"} & node_names


def test_manager_can_choose_glob_grep_read_chain(app_settings):
    class GlobGrepReadLLM:
        enabled = False

        def run_manager_turn(self, **context):
            tool_names = [item["tool_name"] for item in context["executed_tools"]]
            if not tool_names:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先发现任务分派算法所在文件。",
                    tool_name="glob_code",
                    tool_arguments={"pattern": "**/*TicketRoutingPolicy.java"},
                )
            if "grep_code" not in tool_names:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="再定位优先级枚举的使用位置。",
                    tool_name="grep_code",
                    tool_arguments={
                        "query": "RoutingPriority",
                        "path": "demo-service",
                    },
                )
            if "read_code" not in tool_names:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="读取算法实现以验证分支。",
                    tool_name="read_code",
                    tool_arguments={
                        "path": "demo-service/src/main/java/com/example/support/TicketRoutingPolicy.java",
                        "start_line": 1,
                        "end_line": 40,
                    },
                )
            return ManagerDecisionSchema(
                action="finish",
                rationale="已获得完整源码证据。",
                final_answer=FinalAnswerDraftSchema(
                    intent_type="rule_explanation",
                    facts=["已读取任务分派算法的实现分支。"],
                    inferences=[],
                    open_questions=[],
                    next_steps=[],
                    answer_text="任务分派算法实现已通过源码读取验证。",
                ),
            )

    app = create_app(app_settings)
    with TestClient(app) as client:
        app.state.workflow.llm_service = GlobGrepReadLLM()
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-glob-grep-read",
                "user_query": "定位任务分派算法实现。",
            },
        )

        assert response.status_code == 200
        trace = client.get(f"/api/v1/traces/{response.json()['trace_id']}").json()
        assert [call["tool_name"] for call in trace["tool_calls"]] == [
            "glob_code",
            "grep_code",
            "read_code",
        ]
        assert trace["tool_calls"][-1]["source_refs"][0]["source_ref"].endswith(
            "TicketRoutingPolicy.java:1"
        )


def test_conversation_and_session_views(client):
    chat = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-conv-1",
            "user_query": "thread_id 和 trace_id 有什么区别？",
        },
    ).json()
    thread_id = chat["thread_id"]

    conversations = client.get("/api/v1/conversations")
    detail = client.get(f"/api/v1/conversations/{thread_id}")
    session = client.get(f"/api/v1/sessions/{thread_id}")

    assert conversations.status_code == 200
    assert any(item["thread_id"] == thread_id for item in conversations.json()["items"])
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 2
    assert session.status_code == 200
    assert session.json()["turn_count"] == 1
    assert session.json()["checkpoint_available"] is True
    assert session.json()["checkpoint_id"]


def test_checkpoint_persists_across_app_restart(app_settings):
    first_app = create_app(app_settings)
    with TestClient(first_app) as client_one:
        chat = client_one.post(
            "/api/v1/chat",
            json={
                "thread_id": "thread-restart",
                "request_id": "req-restart-1",
                "user_query": "为什么 工单 TK1001 没有任务分派？",
            },
        ).json()
        first_checkpoint_id = client_one.get("/api/v1/sessions/thread-restart").json()[
            "checkpoint_id"
        ]

    second_app = create_app(app_settings)
    with TestClient(second_app) as client_two:
        session = client_two.get("/api/v1/sessions/thread-restart")
        assert session.status_code == 200
        assert session.json()["checkpoint_available"] is True
        assert session.json()["checkpoint_id"] == first_checkpoint_id
        assert chat["thread_id"] == "thread-restart"


def test_checkpoints_are_isolated_per_request_and_session_resolves_latest(client):
    first = client.post(
        "/api/v1/chat",
        json={
            "thread_id": "thread-request-checkpoints",
            "request_id": "req-checkpoint-one",
            "user_query": "为什么 工单 TK1001 没有任务分派？",
        },
    ).json()
    second = client.post(
        "/api/v1/chat",
        json={
            "thread_id": "thread-request-checkpoints",
            "request_id": "req-checkpoint-two",
            "user_query": "查询最近5条错误日志，并分析原因。",
        },
    ).json()

    first_trace = client.get(f"/api/v1/traces/{first['trace_id']}").json()
    second_trace = client.get(f"/api/v1/traces/{second['trace_id']}").json()
    session = client.get("/api/v1/sessions/thread-request-checkpoints").json()
    workflow = client.app.state.workflow
    first_snapshot = workflow.graph.get_state(
        workflow._graph_config("thread-request-checkpoints", "req-checkpoint-one")
    )
    second_snapshot = workflow.graph.get_state(
        workflow._graph_config("thread-request-checkpoints", "req-checkpoint-two")
    )

    assert first_trace["checkpoint_info"]["checkpoint_id"]
    assert second_trace["checkpoint_info"]["checkpoint_id"]
    assert (
        first_trace["checkpoint_info"]["checkpoint_id"]
        != second_trace["checkpoint_info"]["checkpoint_id"]
    )
    assert session["checkpoint_id"] == second_trace["checkpoint_info"]["checkpoint_id"]
    assert first_snapshot.values["request_id"] == "req-checkpoint-one"
    assert second_snapshot.values["request_id"] == "req-checkpoint-two"
    assert all(
        tool["tool_name"] != "query_logs"
        for tool in first_snapshot.values.get("tool_calls", [])
    )


def test_index_job_adds_searchable_knowledge(client, tmp_path: Path):
    knowledge_file = tmp_path / "kb-extra.md"
    knowledge_file.write_text(
        "独特回归短语：技术支持会话恢复依赖 thread_id 和 checkpoint 持久化。",
        encoding="utf-8",
    )

    index_job = client.post(
        "/api/v1/rag/index-jobs",
        json={"source_uris": [str(knowledge_file)], "full_rebuild": False},
    )
    assert index_job.status_code == 200
    assert index_job.json()["indexed_documents"] == 1
    assert index_job.json()["backend_used"] == "hybrid_elasticsearch"
    assert index_job.json()["indexed_chunks"] >= 1
    assert index_job.json()["index_name"]

    answer = client.post(
        "/api/v1/chat",
        json={
            "request_id": "req-indexed-knowledge",
            "user_query": "技术支持会话恢复依赖什么？",
        },
    )
    assert answer.status_code == 200
    assert any("checkpoint 持久化" in fact for fact in answer.json()["facts"])


def test_knowledge_search_recovers_when_elasticsearch_starts_late(app_settings):
    service = KnowledgeService(app_settings, repository=object())
    service.mark_unavailable(RuntimeError("Connection refused"))

    items = service.search("thread_id 会话恢复")

    assert items
    assert items[0]["document_id"] == "doc-session-trace"
    assert service.last_error is None


def test_bootstrap_does_not_mix_seed_documents_into_an_existing_offline_index(
    app_settings,
):
    service = KnowledgeService(app_settings, repository=object())
    service.reindex(
        knowledge_base_id="kb-test",
        documents=[
            {
                "document_id": "offline-only",
                "title": "离线测试文档",
                "body": "仅由离线索引任务写入的知识内容。",
                "source": "markdown",
                "source_uri": "test://offline-only",
                "project_key": app_settings.default_project_key,
            }
        ],
        full_rebuild=True,
    )
    count_before = service._require_client().count(index=app_settings.rag.write_alias)[
        "count"
    ]

    # Simulate the next process startup: bootstrap must retain the active
    # offline corpus instead of appending the built-in demo documents.
    service._seed_documents_synced = False
    service.bootstrap_indices()
    count_after = service._require_client().count(index=app_settings.rag.write_alias)[
        "count"
    ]

    assert count_before == count_after == 1


def test_knowledge_indexing_writes_large_corpora_in_bulk_batches(
    app_settings, monkeypatch
):
    class FakeModels:
        def __init__(self):
            self.batch_sizes: list[int] = []

        def embed_documents(self, texts):
            self.batch_sizes.append(len(texts))
            return [[0.0] * app_settings.rag.embedding_dimensions for _ in texts]

    models = FakeModels()
    service = KnowledgeService(app_settings, repository=object(), models=models)
    service._BULK_CHUNK_BATCH_SIZE = 2
    client = service._require_client()
    bulk_calls: list[tuple[int, bool]] = []
    original_bulk = client.bulk

    def capture_bulk(*, operations, refresh=False):
        bulk_calls.append((len(operations), refresh))
        return original_bulk(operations=operations, refresh=refresh)

    monkeypatch.setattr(client, "bulk", capture_bulk)
    monkeypatch.setattr(
        "tech_support_agent.knowledge.chunk_document",
        lambda *_args, **_kwargs: [
            {
                "chunk_id": f"chunk-{index}",
                "chunk_no": index,
                "section_path": "test",
                "content": f"测试分片 {index}",
            }
            for index in range(1, 6)
        ],
    )

    indexed_chunks = service._sync_knowledge_documents(
        [
            {
                "document_id": "batched-document",
                "title": "批量写入测试",
                "body": "测试内容",
                "source_uri": "test://batched-document",
                "project_key": app_settings.default_project_key,
            }
        ],
        target_index="batched-test-index",
    )

    assert indexed_chunks == 5
    assert models.batch_sizes == [2, 2, 1]
    assert bulk_calls == [(4, False), (4, False), (2, True)]


def test_knowledge_search_diversifies_results_across_documents(
    app_settings, monkeypatch
):
    service = KnowledgeService(app_settings, repository=object())
    service._seed_documents_synced = True
    hits = [
        {
            "_score": 0.9,
            "_rrf_rank": 1,
            "_source": {
                "document_id": "doc-model-score",
                "chunk_id": "doc-model-score::1",
                "chunk_no": 1,
                "title": "模型分运行规范",
                "section_path": "概述",
                "content": "模型分支持离线计算和主备切换。",
                "source": "markdown",
                "source_uri": "test://model-score",
            },
        },
        {
            "_score": 0.8,
            "_rrf_rank": 2,
            "_source": {
                "document_id": "doc-model-score-guide",
                "chunk_id": "doc-model-score-guide::1",
                "chunk_no": 2,
                "title": "模型分调度指南",
                "section_path": "调度与兜底",
                "content": "离线模型分每日 4:00-5:30 批量计算，兜底值为 -99。",
                "source": "markdown",
                "source_uri": "test://model-score-guide",
            },
        },
    ]
    monkeypatch.setattr(
        service,
        "_hybrid_search",
        lambda query, *, project_key: hits,
    )
    monkeypatch.setattr(service, "_rerank", lambda query, candidates: candidates)

    items = service.search("模型分计算时间和兜底值", top_k=2)

    assert [item["chunk_no"] for item in items] == [1, 2]
    assert "每日 4:00-5:30" in items[1]["content"]
    assert {item["source_uri"] for item in items} == {
        "test://model-score",
        "test://model-score-guide",
    }


def test_knowledge_search_keeps_hybrid_hits_when_reranker_is_unavailable(
    app_settings, monkeypatch
):
    service = KnowledgeService(app_settings, repository=object())
    service._seed_documents_synced = True
    hits = [
        {
            "_score": 0.9,
            "_rrf_rank": 1,
            "_source": {
                "document_id": "doc-reranker-fallback",
                "chunk_id": "doc-reranker-fallback::1",
                "chunk_no": 1,
                "title": "任务分派说明",
                "section_path": "概述",
                "content": "任务分派是将工单按策略分配给技术支持团队和技术支持员。",
                "source": "markdown",
                "source_uri": "test://reranker-fallback",
            },
        }
    ]
    monkeypatch.setattr(service, "_hybrid_search", lambda *_args, **_kwargs: hits)
    monkeypatch.setattr(
        service,
        "_rerank",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RagModelUnavailableError("本地重排模型不可用")
        ),
    )

    items = service.search("什么是任务分派", top_k=1)

    assert len(items) == 1
    assert items[0]["retrieval"]["mode"] == "hybrid_reranker_unavailable"
    assert items[0]["retrieval"]["degraded_reason"] == "本地重排模型不可用"
    assert service.last_error is None


def test_rag_model_download_retries_from_partial_file(app_settings, monkeypatch, tmp_path: Path):
    class FakeDownload:
        def __init__(self, chunks, error=None):
            self.status_code = 206
            self.chunks = chunks
            self.error = error

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self, **_kwargs):
            yield from self.chunks
            if self.error:
                raise self.error

    class FakeClient:
        def __init__(self):
            self.headers: list[dict[str, str]] = []
            self.responses = [
                FakeDownload([b"partial"], OSError("mirror disconnected")),
                FakeDownload([b"-complete"]),
            ]

        def stream(self, _method, _url, *, headers, **_kwargs):
            self.headers.append(headers)
            return self.responses.pop(0)

    models = LocalRagModels(app_settings.rag)
    partial = tmp_path / "model.safetensors.part"
    client = FakeClient()
    monkeypatch.setattr("tech_support_agent.rag_models.sleep", lambda _seconds: None)

    models._download_file_with_resume(client, "https://example.test/model", partial)

    assert partial.read_bytes() == b"partial-complete"
    assert client.headers == [{}, {"Range": "bytes=7-"}]


def test_rag_model_download_merges_parallel_segments_after_existing_prefix(
    app_settings, monkeypatch, tmp_path: Path
):
    payload = b"0123456789abcdef"
    models = LocalRagModels(
        replace(
            app_settings.rag,
            embedding_download_parallelism=2,
            embedding_download_segment_bytes=4,
        )
    )
    partial = tmp_path / "model.safetensors.part"
    partial.write_bytes(payload[:4])
    downloaded_segments: list[tuple[int, int]] = []

    def write_segment(_url, start, end, segment):
        downloaded_segments.append((start, end))
        segment.write_bytes(payload[start : end + 1])

    monkeypatch.setattr(models, "_download_segment_with_retry", write_segment)

    models._download_file_in_segments(object(), "https://example.test/model", partial, len(payload))

    assert partial.read_bytes() == payload
    assert downloaded_segments == [(4, 7), (8, 11), (12, 15)]


def test_citation_deduplication_keeps_distinct_passages_from_one_document():
    workflow = object.__new__(AgentWorkflow)
    source_ref = "test://model-score"
    citations = workflow._unique_refs(
        [
            SourceReference(
                source_type="knowledge",
                source_ref=source_ref,
                title="模型分运行规范",
                snippet="概述：模型分支持离线计算。",
            ),
            SourceReference(
                source_type="knowledge",
                source_ref=source_ref,
                title="模型分运行规范",
                snippet="离线模型分每日 4:00-5:30 批量计算，兜底值为 -99。",
            ),
        ]
    )

    assert len(citations) == 2


def test_app_still_serves_log_queries_when_knowledge_bootstrap_fails(
    app_settings, monkeypatch
):
    def broken_bootstrap(self):
        raise RuntimeError("Connection refused")

    monkeypatch.setattr(
        "tech_support_agent.knowledge.KnowledgeService.bootstrap_indices",
        broken_bootstrap,
    )

    app = create_app(app_settings)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-log-bootstrap-fail-1",
                "user_query": "排查 工单 TK1002 任务失败原因",
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["intent_type"] == "troubleshooting"
        trace = client.get(f"/api/v1/traces/{payload['trace_id']}")
        assert trace.status_code == 200
        assert any(
            tool_call["tool_name"] == "query_logs"
            for tool_call in trace.json()["tool_calls"]
        )


def test_final_answer_fallback_does_not_leak_raw_tool_evidence(app_settings):
    class FinalUnavailableLLM:
        enabled = True

        def __init__(self):
            self.final_attempts = 0

        def run_manager_turn(self, **context):
            if not context["executed_tools"]:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先查询错误日志。",
                    tool_name="query_logs",
                    tool_arguments={"query": "ERROR", "level": "ERROR", "limit": 5},
                )
            return ManagerDecisionSchema(
                action="finish",
                rationale="工具证据已获取。",
            )

        def run_final_turn(self, **context):
            self.final_attempts += 1
            return None

    app = create_app(app_settings)
    with TestClient(app) as client:
        app.state.workflow.llm_service = FinalUnavailableLLM()
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-final-fallback-evidence",
                "user_query": "查询最近5条错误日志，并分析原因。",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert "最终答复模型在 2 次尝试后仍未返回可解析的答复" in payload["answer_text"]
        assert "日志查询实际返回 5 条记录" not in payload["answer_text"]
        assert payload["citations"]
        assert payload["next_steps"]
        assert app.state.workflow.llm_service.final_attempts == app_settings.final_answer_attempts

        trace = client.get(f"/api/v1/traces/{payload['trace_id']}")
        assert trace.status_code == 200
        assert trace.json()["failure_tag"] == "final_answer_unavailable"


def test_codex_mcp_tool_client_supports_running_event_loop(monkeypatch):
    client = CodexMCPToolClient(
        "fake_server",
        MCPServerConfig(url="http://fake-server.local/mcp"),
        timeout_seconds=1,
    )

    async def fake_call(tool_name: str, arguments: dict[str, object]):
        return {"tool_name": tool_name, "arguments": arguments}

    monkeypatch.setattr(client, "_call_tool_async", fake_call)

    async def run_call():
        return client.call_tool("search_logs", {"query": "ERROR"})

    payload = asyncio.run(run_call())

    assert payload["tool_name"] == "search_logs"
    assert payload["arguments"]["query"] == "ERROR"


def test_context_assembler_renders_target_request_and_keeps_tool_pair_paired():
    assembly = ContextAssembler().assemble(
        system_prompt="规则",
        user_query="排查错误",
        conversation_summary="旧结论",
        recent_messages=[{"role": "user", "content": "历史问题"}],
        context_events=[
            {
                "type": "model_tool_call",
                "call_id": "call-1",
                "tool_name": "query_logs",
                "arguments": {"query": "ERROR"},
            },
            {"type": "tool_result", "call_id": "call-1", "result": {"summary": "命中"}},
        ],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        input_budget_tokens=200,
        tool_schema_tokens=0,
        max_recent_messages=4,
        max_recent_tool_results=2,
    )

    assert [message.type for message in assembly.messages] == [
        "system",
        "human",
        "human",
        "human",
        "human",
        "ai",
        "tool",
    ]
    assert "<session_memory>" in assembly.messages[1].content
    assert assembly.messages[2].content == "历史问题"
    assert "<runtime_context>" in assembly.messages[3].content
    assert assembly.messages[4].content == "排查错误"
    assert sum(
        str(message.content).count("排查错误") for message in assembly.messages
    ) == 1
    assert assembly.messages[6].tool_call_id == "call-1"


def test_context_assembler_places_agent_state_after_append_only_history():
    history = [
        {"role": "user", "content": "上一轮问题"},
        {"role": "assistant", "content": "上一轮回答"},
    ]
    state = {
        "active_phase": "manager",
        "allowed_tools": ["get_business_context", "submit_final_answer"],
        "goal": "验证工单状态",
        "constraints": ["每轮最多调用一个工具"],
    }

    assembly = ContextAssembler().assemble(
        system_prompt="共享规则",
        user_query="当前问题",
        conversation_summary="滚动摘要",
        recent_messages=history,
        context_events=[],
        runtime_context={"project_key": "demo"},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        input_budget_tokens=10_000,
        tool_schema_tokens=0,
        max_recent_messages=8,
        max_recent_tool_results=4,
        agent_state=state,
    )

    assert [message.type for message in assembly.messages[:5]] == [
        "system",
        "human",
        "human",
        "ai",
        "human",
    ]
    assert "<session_memory>" in str(assembly.messages[1].content)
    assert [assembly.messages[2].content, assembly.messages[3].content] == [
        "上一轮问题",
        "上一轮回答",
    ]
    assert "<agent_state>" in str(assembly.messages[4].content)
    assert "验证工单状态" in str(assembly.messages[4].content)
    assert "<runtime_context>" in str(assembly.messages[5].content)
    assert assembly.messages[6].content == "当前问题"


def test_tool_manifest_derives_manager_and_final_phase_subsets():
    catalog = [
        {
            "name": "get_business_context",
            "description": "查询业务上下文",
            "parameters": {
                "type": "object",
                "properties": {"ticketId": {"type": "string"}},
                "required": ["ticketId"],
                "additionalProperties": False,
            },
        }
    ]
    manifest = ManagerModelGateway._build_tool_manifest(catalog)

    manager_names = {
        entry.name
        for entry in manifest
        if "manager" in entry.allowed_phases
    }
    final_names = {
        entry.name for entry in manifest if "final" in entry.allowed_phases
    }
    manager_state = ManagerModelGateway._agent_state_for_phase(manifest, "manager")
    final_state = ManagerModelGateway._agent_state_for_phase(manifest, "final")

    assert manager_names == {"get_business_context", "submit_final_answer"}
    assert final_names == {"submit_final_answer", "request_more_evidence"}
    assert manager_state["allowed_tools"] == [
        "get_business_context",
        "submit_final_answer",
    ]
    assert final_state["allowed_tools"] == [
        "submit_final_answer",
        "request_more_evidence",
    ]


def test_final_parser_rejects_manager_only_tool_call(app_settings):
    from langchain_core.messages import AIMessage

    gateway = ManagerModelGateway(app_settings)
    parsed = gateway._parse_model_response(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_business_context",
                    "args": {"ticketId": "EVAL-TK1001"},
                    "id": "manager-only-call",
                }
            ],
        ),
        allowed_tool_names={"submit_final_answer", "request_more_evidence"},
        tool_argument_schemas={},
        failure_scope="final",
    )

    assert parsed.decision is None
    assert parsed.outcome == "unregistered_tool"
    assert parsed.failure_tag == "final_answer_unavailable"


def test_context_assembler_only_renders_persisted_memory_without_trimming_history():
    recent_messages = [
        {"role": "user", "content": f"历史问题 {index}：需要保留的业务线索"}
        for index in range(8)
    ]
    assembly = ContextAssembler().assemble(
        system_prompt="规则",
        user_query="当前问题",
        conversation_summary="已有会话结论",
        recent_messages=recent_messages,
        context_events=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        input_budget_tokens=120,
        tool_schema_tokens=0,
        max_recent_messages=4,
        max_recent_tool_results=2,
    )

    assert assembly.compaction_applied is False
    assert assembly.compaction_summary == "已有会话结论"
    assert sum(
        "历史问题" in str(message.content) for message in assembly.messages
    ) == 8
    assert assembly.tokens_after_trim == assembly.tokens_before_trim
    assert assembly.fits_budget is False


def test_repository_loads_only_complete_historical_tool_pairs(app_settings):
    app = create_app(app_settings)
    with TestClient(app):
        repository = app.state.repository
        thread_id = "thread-history-protocol-store"
        request_id = "request-history-protocol-store"
        trace_id = "trace-history-protocol-store"
        events = [
            {
                "type": "model_tool_call",
                "call_id": "call-complete",
                "tool_name": "query_logs",
                "arguments": {"query": "ERROR"},
            },
            {
                "type": "tool_result",
                "call_id": "call-complete",
                "result": {"summary": "找到 ERROR"},
            },
            {
                "type": "model_tool_call",
                "call_id": "call-missing-result",
                "tool_name": "query_logs",
                "arguments": {"query": "WARN"},
            },
            {
                "type": "tool_result",
                "call_id": "call-missing-call",
                "result": {"summary": "不能重放"},
            },
        ]
        repository.register_request_start(
            thread_id=thread_id,
            request_id=request_id,
            payload_hash="history-protocol-hash",
            trace_id=trace_id,
        )
        repository.add_message(
            message_id="message-history-protocol-user",
            thread_id=thread_id,
            request_id=request_id,
            trace_id=trace_id,
            seq_no=1,
            role="user",
            content="查询历史错误",
        )
        repository.add_message(
            message_id="message-history-protocol-assistant",
            thread_id=thread_id,
            request_id=request_id,
            trace_id=trace_id,
            seq_no=2,
            role="assistant",
            content="历史查询完成",
        )
        repository.save_trace(
            {
                "trace_id": trace_id,
                "thread_id": thread_id,
                "request_id": request_id,
                "user_query": "查询历史错误",
                "intent_type": "troubleshooting",
                "identifiers": {},
                "workflow_version": "test",
                "prompt_version": "test",
                "provider_name": "test",
                "model_profile": "test",
                "reasoning_display_mode": "off",
                "provider_continuation_mode": "none",
                "tool_calls": [],
                "node_transitions": [],
                "middleware_events": [],
                "schema_validation_results": [],
                "final_answer": {},
                "latency_ms": 0,
                "token_usage": {},
                "model_calls": [],
                "context_events": events,
                "failure_tag": None,
            }
        )
        repository.complete_request(
            thread_id=thread_id,
            request_id=request_id,
            response_body={},
        )

        turns = repository.list_completed_context_turns_after(thread_id=thread_id)

    assert len(turns) == 1
    assert [event["call_id"] for event in turns[0]["context_events"]] == [
        "call-complete",
        "call-complete",
    ]


def test_context_assembler_replays_historical_protocol_inside_its_turn():
    history_turns = [
        {
            "messages": [
                {"role": "user", "content": "第一轮查询 ERROR"},
                {"role": "assistant", "content": "第一轮完成"},
            ],
            "context_events": [
                {
                    "type": "model_tool_call",
                    "call_id": "history-call-1",
                    "tool_name": "query_logs",
                    "arguments": {"query": "ERROR"},
                },
                {
                    "type": "tool_result",
                    "call_id": "history-call-1",
                    "result": {"summary": "ERROR 已压缩为证据"},
                },
                {
                    "type": "model_tool_call",
                    "call_id": "incomplete-call",
                    "tool_name": "query_logs",
                    "arguments": {"query": "WARN"},
                },
            ],
        }
    ]
    recent_messages = history_turns[0]["messages"]
    assembly = ContextAssembler().assemble(
        system_prompt="规则",
        user_query="继续分析 ERROR",
        conversation_summary="已有会话摘要",
        recent_messages=recent_messages,
        history_turns=history_turns,
        context_events=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        input_budget_tokens=10_000,
        tool_schema_tokens=0,
        max_recent_messages=4,
        max_recent_tool_results=2,
    )

    assert [message.type for message in assembly.messages] == [
        "system",
        "human",
        "human",
        "ai",
        "tool",
        "ai",
        "human",
        "human",
    ]
    assert assembly.messages[2].content == "第一轮查询 ERROR"
    assert assembly.messages[3].tool_calls[0]["args"] == {"query": "ERROR"}
    assert assembly.messages[4].tool_call_id == "history-call-1"
    assert assembly.messages[5].content == "第一轮完成"
    assert "incomplete-call" not in str(assembly.messages)

    final_assembly = ContextAssembler().assemble(
        system_prompt="最终回答规则",
        user_query="继续分析 ERROR",
        conversation_summary="已有会话摘要",
        recent_messages=recent_messages,
        history_turns=history_turns,
        context_events=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        input_budget_tokens=10_000,
        tool_schema_tokens=0,
        max_recent_messages=4,
        max_recent_tool_results=2,
        tool_context_mode="evidence",
    )
    assert not any(message.type == "tool" for message in final_assembly.messages)


class CapturingCompactionLLM:
    def __init__(
        self,
        *,
        full_context_tokens: int = 30_000,
        compacted_context_tokens: int = 120,
        fail_summary: bool = False,
    ):
        self.enabled = False
        self.full_context_tokens = full_context_tokens
        self.compacted_context_tokens = compacted_context_tokens
        self.fail_summary = fail_summary
        self.summary_inputs: list[dict[str, object]] = []
        self.manager_contexts: list[dict[str, object]] = []

    def estimate_context_tokens(self, **context):
        recent_messages = context["recent_messages"]
        return (
            self.full_context_tokens
            if len(recent_messages) > 8
            else self.compacted_context_tokens
        )

    def run_context_summary(self, **context):
        self.summary_inputs.append(
            {
                "existing_summary": context["existing_summary"],
                "context_items": context["context_items"],
            }
        )
        if self.fail_summary:
            return ContextSummaryTurn(
                summary=None,
                model_calls=[
                    {
                        "purpose": "context_summary",
                        "status": "failed",
                        "error_type": "test_summary_failure",
                    }
                ],
                error="test_summary_failure",
            )
        prior = str(context["existing_summary"] or "")
        fragments = [
            message["content"]
            for item in context["context_items"]
            for message in item.get("messages", [])
        ]
        return ContextSummaryTurn(
            summary="\n".join(part for part in [prior, *fragments] if part),
            model_calls=[
                {
                    "purpose": "context_summary",
                    "status": "succeeded",
                    "usage": {"input_tokens": 12, "output_tokens": 4},
                }
            ],
        )

    def run_manager_turn(self, **context):
        self.manager_contexts.append(context)
        return ManagerDecisionSchema(
            action="finish",
            rationale="测试摘要后的上下文。",
            final_answer=FinalAnswerDraftSchema(
                intent_type="knowledge_qa",
                facts=["测试上下文已装配。"],
                answer_text="测试回答。",
            ),
        )


class ProtocolCompactionLLM(CapturingCompactionLLM):
    def __init__(self, *, fail_summary: bool = False):
        super().__init__(fail_summary=fail_summary)
        self.estimated_contexts: list[dict[str, object]] = []

    def estimate_context_tokens(self, **context):
        self.estimated_contexts.append(context)
        # A manager candidate with three complete protocol pairs is above the
        # soft waterline. The compacted tail has only two pairs.
        if context.get("purpose") == "manager" and len(context["context_events"]) > 4:
            return 30_000
        return 120


def _seed_completed_context_turns(client, thread_id: str, count: int) -> None:
    for index in range(count):
        response = client.post(
            "/api/v1/chat",
            json={
                "thread_id": thread_id,
                "request_id": f"req-history-{index}",
                "user_query": f"历史约束 {index}：后续回答必须保留。",
            },
        )
        assert response.status_code == 200


def _tool_protocol_state(app_settings, *, event_count: int = 3) -> dict[str, object]:
    context_events = []
    tool_calls = []
    for index in range(event_count):
        call_id = f"call-unified-{index}"
        context_events.extend(
            [
                {
                    "type": "model_tool_call",
                    "call_id": call_id,
                    "tool_name": "query_logs",
                    "arguments": {"query": f"ERROR-{index}", "limit": 10},
                },
                {
                    "type": "tool_result",
                    "call_id": call_id,
                    "result": {
                        "summary": f"工具结果 {index}",
                        "key_facts": [f"证据 {index}"],
                    },
                },
            ]
        )
        tool_calls.append(
            {
                "tool_name": "query_logs",
                "outcome": "success",
                "summary": f"工具结果 {index}",
                "key_facts": [f"证据 {index}"],
                "source_refs": [{"source_ref": f"trace://{index}"}],
                "structured_fields": {"executed": True},
            }
        )
    return {
        "thread_id": "thread-unified-protocol",
        "request_id": "request-unified-protocol",
        "model_profile": app_settings.llm.profile_id,
        "user_query": "继续分析工具结果",
        "project_context": app_settings.default_project_key,
        "runtime_context": {},
        "known_identifiers": {},
        "time_range": {},
        "context_summary": "已有会话摘要",
        "recent_messages": [],
        "context_history_turns": [],
        "context_archive_summary_version": 0,
        "context_archive_covered_seq_no": 0,
        "context_archive_covered_request_id": None,
        "context_compacted_tool_call_ids": [],
        "context_events": context_events,
        "tool_calls": tool_calls,
        "provider_continuation_artifact": {},
    }


def test_pre_call_compaction_summarizes_historical_protocol_pairs(app_settings):
    app = create_app(app_settings)
    with TestClient(app):
        workflow = app.state.workflow
        llm = ProtocolCompactionLLM()
        workflow.llm_service = llm
        history_turns = []
        for index in range(5):
            history_turns.append(
                {
                    "request_id": f"history-protocol-{index}",
                    "end_seq_no": (index + 1) * 2,
                    "messages": [
                        {"role": "user", "content": f"历史问题 {index}"},
                        {"role": "assistant", "content": f"历史结论 {index}"},
                    ],
                    "tool_calls": [],
                    "context_events": [
                        {
                            "type": "model_tool_call",
                            "call_id": f"history-call-{index}",
                            "tool_name": "query_logs",
                            "arguments": {"query": f"ERROR-{index}"},
                        },
                        {
                            "type": "tool_result",
                            "call_id": f"history-call-{index}",
                            "result": {
                                "summary": f"历史工具结果 {index}",
                                "key_facts": [f"历史证据 {index}"],
                            },
                        },
                    ],
                }
            )
        state = _tool_protocol_state(app_settings, event_count=0)
        state["context_history_turns"] = history_turns
        state["recent_messages"] = workflow._flatten_turn_messages(history_turns)

        def estimate_historical_protocols(**context):
            return 30_000 if len(context["history_turns"]) > 4 else 120

        llm.estimate_context_tokens = estimate_historical_protocols
        compacted = workflow._compact_context_before_model(
            state, purpose="manager", runtime_context={}
        )

    summary_item = llm.summary_inputs[0]["context_items"][0]
    assert summary_item["kind"] == "completed_turn"
    assert summary_item["tool_protocol_pairs"][0]["arguments"] == {
        "query": "ERROR-0"
    }
    assert summary_item["tool_protocol_pairs"][0]["result"]["summary"] == "历史工具结果 0"
    assert len(compacted.history_turns) == 4
    assert len(compacted.recent_messages) == 8
    assert "历史问题 0" in compacted.context_summary


def test_pre_call_compaction_unifies_old_tool_protocol_pairs(app_settings):
    app = create_app(app_settings)
    with TestClient(app):
        workflow = app.state.workflow
        llm = ProtocolCompactionLLM()
        workflow.llm_service = llm
        state = _tool_protocol_state(app_settings)

        compacted = workflow._compact_context_before_model(
            state, purpose="manager", runtime_context={}
        )

        assert not compacted.blocked
        items = llm.summary_inputs[0]["context_items"]
        assert [item["kind"] for item in items] == ["tool_protocol_pair"]
        assert items[0]["arguments"]["query"] == "ERROR-0"
        assert items[0]["result"]["summary"] == "工具结果 0"
        assert compacted.compacted_tool_call_ids == ["call-unified-0"]
        assert [event["call_id"] for event in compacted.context_events] == [
            "call-unified-1",
            "call-unified-1",
            "call-unified-2",
            "call-unified-2",
        ]
        assert compacted.context_budget["compacted_tool_pair_count"] == 1
        assert compacted.context_budget["state_only"] is True

        state.update(
            {
                "context_summary": compacted.context_summary,
                "recent_messages": compacted.recent_messages,
                "context_history_turns": compacted.history_turns,
                "context_compacted_tool_call_ids": compacted.compacted_tool_call_ids,
            }
        )
        second = workflow._compact_context_before_model(
            state, purpose="manager", runtime_context={}
        )
        assert len(llm.summary_inputs) == 1
        assert second.compacted_tool_call_ids == ["call-unified-0"]


def test_soft_compaction_failure_keeps_a_prompt_below_hard_budget(app_settings):
    app = create_app(app_settings)
    with TestClient(app):
        workflow = app.state.workflow
        llm = ProtocolCompactionLLM(fail_summary=True)
        workflow.llm_service = llm
        state = _tool_protocol_state(app_settings)
        llm.estimate_context_tokens = lambda **context: 20_000

        compacted = workflow._compact_context_before_model(
            state, purpose="manager", runtime_context={}
        )

        assert not compacted.blocked
        assert compacted.context_summary == "已有会话摘要"
        assert compacted.context_events == state["context_events"]
        assert compacted.context_budget["reason"] == "summary_failed"


def test_final_pre_call_compaction_keeps_evidence_projection(app_settings):
    app = create_app(app_settings)
    with TestClient(app):
        workflow = app.state.workflow
        llm = ProtocolCompactionLLM()
        workflow.llm_service = llm
        state = _tool_protocol_state(app_settings, event_count=1)
        history_turns = [
            {
                "request_id": f"history-final-{index}",
                "end_seq_no": (index + 1) * 2,
                "messages": [
                    {"role": "user", "content": f"历史问题 {index}"},
                    {"role": "assistant", "content": f"历史结论 {index}"},
                ],
                "tool_calls": [],
            }
            for index in range(5)
        ]
        state["context_history_turns"] = history_turns
        state["recent_messages"] = workflow._flatten_turn_messages(history_turns)
        estimates: list[dict[str, object]] = []

        def estimate_final(**context):
            estimates.append(context)
            return 30_000 if len(context["recent_messages"]) > 8 else 120

        llm.estimate_context_tokens = estimate_final
        compacted = workflow._compact_context_before_model(
            state, purpose="final", runtime_context={}
        )

        assert not compacted.blocked
        assert estimates[0]["purpose"] == "final"
        assert len(compacted.recent_messages) == 8
        assert compacted.context_budget["compacted_tool_pair_count"] == 0
        assembly = ContextAssembler().assemble(
            system_prompt="最终答复规则",
            user_query=state["user_query"],
            conversation_summary=compacted.context_summary,
            recent_messages=compacted.recent_messages,
            context_events=compacted.context_events,
            runtime_context={},
            known_identifiers={},
            time_range={},
            executed_tools=workflow._tool_context(state),
            input_budget_tokens=100_000,
            tool_schema_tokens=0,
            max_recent_messages=8,
            max_recent_tool_results=5,
            tool_context_mode="evidence",
        )
        projection = assembly.final_context_projection or {}
        assert projection["selected_source_refs"] == ["trace://0"]
        assert not any(message.type == "tool" for message in assembly.messages)


def test_compaction_stops_when_rebuilt_prompt_still_exceeds_hard_budget(app_settings):
    app = create_app(app_settings)
    with TestClient(app):
        workflow = app.state.workflow
        llm = ProtocolCompactionLLM()
        workflow.llm_service = llm
        state = _tool_protocol_state(app_settings)
        llm.estimate_context_tokens = lambda **context: 30_000

        compacted = workflow._compact_context_before_model(
            state, purpose="manager", runtime_context={}
        )

        assert compacted.blocked
        assert compacted.context_budget["reason"] == "summary_still_over_hard_budget"
        assert compacted.compacted_tool_call_ids == []


def test_rolling_context_summary_compacts_only_old_complete_turns(app_settings):
    app = create_app(app_settings)
    with TestClient(app) as client:
        thread_id = "thread-context-roll"
        _seed_completed_context_turns(client, thread_id, 5)
        llm = CapturingCompactionLLM()
        app.state.workflow.llm_service = llm

        response = client.post(
            "/api/v1/chat",
            json={
                "thread_id": thread_id,
                "request_id": "req-current-context",
                "user_query": "当前请求不得写进历史摘要。",
            },
        )

        assert response.status_code == 200
        archive = app.state.repository.get_session_archive(thread_id)
        assert archive is not None
        assert archive.context_summary_version == 1
        assert archive.context_summary_covered_request_id == "req-history-0"
        assert archive.context_summary_covered_seq_no == 2
        assert "历史约束 0" in archive.context_summary
        assert len(llm.summary_inputs) == 1
        assert "当前请求不得写进历史摘要" not in json.dumps(
            llm.summary_inputs, ensure_ascii=False
        )
        assert len(llm.manager_contexts[0]["recent_messages"]) == 8
        assert all(
            item["content"] != "当前请求不得写进历史摘要。"
            for item in llm.manager_contexts[0]["recent_messages"]
        )

        trace = client.get(f"/api/v1/traces/{response.json()['trace_id']}").json()
        event = next(
            item
            for item in trace["middleware_events"]
            if item["hook"] == "context_compaction"
        )
        assert event["detail"] == "context_compaction_succeeded"
        assert event["metadata"]["summary_version"] == 1
        assert trace["model_calls"][0]["purpose"] == "context_summary"
        assert "context_summary" not in client.get(
            f"/api/v1/conversations/{thread_id}"
        ).json()
        assert "context_summary" not in client.get(
            f"/api/v1/sessions/{thread_id}"
        ).json()


def test_rolling_context_summary_advances_incrementally_without_recovering_old_turns(
    app_settings,
):
    app = create_app(app_settings)
    with TestClient(app) as client:
        thread_id = "thread-context-incremental"
        _seed_completed_context_turns(client, thread_id, 5)
        llm = CapturingCompactionLLM()
        app.state.workflow.llm_service = llm
        first = client.post(
            "/api/v1/chat",
            json={
                "thread_id": thread_id,
                "request_id": "req-current-first",
                "user_query": "继续第一个当前问题。",
            },
        )
        assert first.status_code == 200
        llm.summary_inputs.clear()

        second = client.post(
            "/api/v1/chat",
            json={
                "thread_id": thread_id,
                "request_id": "req-current-second",
                "user_query": "继续第二个当前问题。",
            },
        )

        assert second.status_code == 200
        archive = app.state.repository.get_session_archive(thread_id)
        assert archive is not None
        assert archive.context_summary_version == 2
        assert archive.context_summary_covered_request_id == "req-history-1"
        summarized = json.dumps(
            llm.summary_inputs[0]["context_items"], ensure_ascii=False
        )
        assert "历史约束 1" in summarized
        assert "历史约束 0" not in summarized


def test_context_compaction_does_not_run_below_trigger(app_settings):
    app = create_app(app_settings)
    with TestClient(app) as client:
        thread_id = "thread-context-threshold"
        _seed_completed_context_turns(client, thread_id, 5)
        llm = CapturingCompactionLLM(full_context_tokens=10_000)
        app.state.workflow.llm_service = llm

        response = client.post(
            "/api/v1/chat",
            json={
                "thread_id": thread_id,
                "request_id": "req-context-below-trigger",
                "user_query": "预算尚未达到阈值。",
            },
        )

        assert response.status_code == 200
        archive = app.state.repository.get_session_archive(thread_id)
        assert archive is not None
        assert archive.context_summary_version == 0
        assert not llm.summary_inputs


def test_context_compaction_failure_stops_main_agent_without_losing_history(app_settings):
    app = create_app(app_settings)
    with TestClient(app) as client:
        thread_id = "thread-context-failure"
        _seed_completed_context_turns(client, thread_id, 5)
        llm = CapturingCompactionLLM(fail_summary=True)
        app.state.workflow.llm_service = llm

        response = client.post(
            "/api/v1/chat",
            json={
                "thread_id": thread_id,
                "request_id": "req-context-failure",
                "user_query": "这条历史必须仍然可见。",
            },
        )

        assert response.status_code == 200
        assert "最终回答生成失败" in response.json()["answer_text"]
        assert not llm.manager_contexts
        archive = app.state.repository.get_session_archive(thread_id)
        assert archive is not None
        assert archive.context_summary_version == 0
        detail = client.get(f"/api/v1/conversations/{thread_id}").json()
        assert len(detail["messages"]) == 12
        trace = client.get(f"/api/v1/traces/{response.json()['trace_id']}").json()
        assert trace["failure_tag"] == "context_compaction_failed"


def test_context_assembler_replays_all_uncompacted_tool_pairs():
    events = []
    tools = []
    for index in range(3):
        events.extend(
            [
                {
                    "type": "model_tool_call",
                    "call_id": f"call-{index}",
                    "tool_name": "query_logs",
                    "arguments": {"query": f"ERROR-{index}"},
                },
                {
                    "type": "tool_result",
                    "call_id": f"call-{index}",
                    "result": {"summary": f"结果 {index}", "raw": "x" * 10_000},
                },
            ]
        )
        tools.append(
            {
                "tool_name": "query_logs",
                "summary": f"结果 {index}",
                "key_facts": [f"事实 {index}"],
                "source_refs": [{"source_ref": f"trace://{index}"}],
                "structured_fields": {"executed": True},
            }
        )

    assembly = ContextAssembler().assemble(
        system_prompt="规则",
        user_query="当前问题",
        conversation_summary="累计摘要",
        recent_messages=[],
        context_events=events,
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=tools,
        input_budget_tokens=100_000,
        tool_schema_tokens=0,
        max_recent_messages=8,
        max_recent_tool_results=5,
    )

    assert [message.type for message in assembly.messages][-6:] == [
        "ai",
        "tool",
        "ai",
        "tool",
        "ai",
        "tool",
    ]
    assert "结果 0" in str(assembly.messages[-5].content)


def test_context_assembler_renders_final_tool_evidence_without_protocol_messages():
    events = [
        {
            "type": "model_tool_call",
            "call_id": "call-final-code",
            "tool_name": "read_code",
            "arguments": {"query": "RoutingPriority"},
        },
        {
            "type": "tool_result",
            "call_id": "call-final-code",
            "result": {"summary": "命中代码"},
        },
    ]
    tools = [
        {
            "tool_name": "read_code",
            "summary": "读取 1 个代码片段。",
            "key_facts": ["任务分派策略按枚举选择实现。"],
            "key_evidence": [
                {
                    "source_ref": "code://TicketRoutingPolicy:13",
                    "snippet": "根据 RoutingPriority 选择任务分派算法。",
                }
            ],
            "source_refs": [{"source_ref": "code://TicketRoutingPolicy:13"}],
            "structured_fields": {"executed": True},
        }
    ]

    assembly = ContextAssembler().assemble(
        system_prompt="最终答复规则",
        user_query="啥是任务分派算法",
        conversation_summary="",
        recent_messages=[],
        context_events=events,
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=tools,
        input_budget_tokens=100_000,
        tool_schema_tokens=0,
        max_recent_messages=8,
        max_recent_tool_results=5,
        retain_current_tool_pairs=2,
        tool_context_mode="evidence",
    )

    assert not any(message.type in {"ai", "tool"} for message in assembly.messages)
    evidence_message = next(
        message.content
        for message in assembly.messages
        if "<supported_evidence>" in str(message.content)
    )
    assert "RoutingPriority" in evidence_message
    assert "code://TicketRoutingPolicy:13" in evidence_message


def test_final_context_projects_all_envelopes_without_protocol_events():
    tools = [
        {
            "tool_name": "read_code",
            "outcome": "success",
            "summary": f"代码证据 {index}",
            "key_facts": [f"事实 {index}"],
            "key_evidence": [
                {
                    "source_ref": f"code://Example:{index}",
                    "snippet": f"实现片段 {index}",
                }
            ],
            "source_refs": [f"code://Example:{index}"],
        }
        for index in range(4)
    ]

    assembly = ContextAssembler().assemble(
        system_prompt="最终答复规则",
        user_query="说明实现",
        conversation_summary="",
        recent_messages=[],
        context_events=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=tools,
        input_budget_tokens=100_000,
        tool_schema_tokens=0,
        max_recent_messages=8,
        max_recent_tool_results=5,
        retain_current_tool_pairs=2,
        tool_context_mode="evidence",
    )

    projection = assembly.final_context_projection
    assert projection is not None
    assert len(projection["supported_evidence"]) == 4
    assert projection["omitted_counts"]["supported_evidence"] == 0
    assert not any(message.type == "tool" for message in assembly.messages)


def test_final_context_separates_supported_evidence_from_tool_status():
    tools = [
        {
            "tool_name": "read_code",
            "outcome": "success",
            "summary": "命中实现",
            "key_facts": ["任务分派算法按优先级选择。"],
            "key_evidence": [
                {
                    "source_ref": "code://Assignment:10",
                    "snippet": "selectAlgorithm(priority)",
                }
            ],
            "source_refs": ["code://Assignment:10"],
        },
        {
            "tool_name": "query_logs",
            "outcome": "error",
            "summary": "日志服务不可用",
            "retryable": True,
            "arguments": {"secret": "must-not-leak"},
            "raw": "raw-result-must-not-leak",
        },
        {
            "tool_name": "get_business_context",
            "outcome": "needs_input",
            "summary": "缺少工单标识",
            "missing_inputs": ["ticketId/requestId"],
        },
        {
            "tool_name": "search_knowledge",
            "outcome": "success",
            "summary": "返回了无来源文本",
            "key_facts": ["该内容不能作为证据。"],
        },
    ]

    assembly = ContextAssembler().assemble(
        system_prompt="最终答复规则",
        user_query="任务分派算法是什么",
        conversation_summary="",
        recent_messages=[],
        context_events=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=tools,
        input_budget_tokens=100_000,
        tool_schema_tokens=0,
        max_recent_messages=8,
        max_recent_tool_results=5,
        tool_context_mode="evidence",
    )

    projection = assembly.final_context_projection
    assert projection is not None
    assert [item["tool_name"] for item in projection["supported_evidence"]] == [
        "read_code"
    ]
    assert {item["outcome"] for item in projection["tool_status"]} == {
        "error",
        "needs_input",
        "success",
    }
    rendered = str(assembly.messages[-1].content)
    assert "<supported_evidence>" in rendered
    assert "<tool_status>" in rendered
    assert rendered.rstrip().endswith("</user_question>")
    assert "must-not-leak" not in rendered
    assert "raw-result-must-not-leak" not in rendered


def test_final_context_selects_whole_evidence_items_within_token_budget():
    token_counter = lambda messages: sum(len(str(message.content)) for message in messages)
    assembler = ContextAssembler(token_counter=token_counter)
    common = {
        "system_prompt": "最终答复规则",
        "user_query": "选择关键证据",
        "conversation_summary": "",
        "recent_messages": [],
        "context_events": [],
        "runtime_context": {},
        "known_identifiers": {},
        "time_range": {},
        "tool_schema_tokens": 80,
        "max_recent_messages": 8,
        "max_recent_tool_results": 5,
        "tool_context_mode": "evidence",
    }
    evidence = lambda index: {
        "tool_name": "read_code",
        "outcome": "success",
        "summary": f"证据 {index}",
        "key_facts": [f"关键事实 {index} " + "x" * 140],
        "key_evidence": [
            {
                "source_ref": f"code://Budget:{index}",
                "snippet": "y" * 180,
            }
        ],
        "source_refs": [f"code://Budget:{index}"],
    }
    one = assembler.assemble(
        **common,
        executed_tools=[evidence(1)],
        input_budget_tokens=100_000,
    )
    constrained = assembler.assemble(
        **common,
        executed_tools=[evidence(1), evidence(2)],
        input_budget_tokens=one.tokens_after_trim + 24,
    )

    projection = constrained.final_context_projection
    assert projection is not None
    assert constrained.fits_budget
    assert constrained.tokens_after_trim <= one.tokens_after_trim + 24
    assert len(projection["supported_evidence"]) == 1
    assert projection["omitted_counts"]["supported_evidence"] == 1


def test_knowledge_tool_reuses_an_identical_successful_query(app_settings):
    class FakeKnowledgeService:
        last_error = None

        def __init__(self):
            self.calls = 0

        def search(self, query, *, top_k, project_key):
            self.calls += 1
            return [
                {
                    "document_id": "doc-1",
                    "chunk_id": "doc-1::1",
                    "chunk_no": 1,
                    "title": "任务分派说明",
                    "section_path": "概述",
                    "content": "任务分派是将技术支持工单按照策略分配给团队和技术支持员的业务过程。",
                    "source_uri": "test://assignment",
                    "retrieval": {
                        "mode": "hybrid_reranked",
                        "index_alias": "test-read",
                        "embedding_model_id": "test-model",
                    },
                }
            ]

    workflow = object.__new__(AgentWorkflow)
    workflow.settings = app_settings
    workflow.knowledge_service = FakeKnowledgeService()
    state = {
        "runtime_context": {"project_key": app_settings.default_project_key},
        "tool_calls": [],
    }
    decision = ManagerDecisionSchema(
        action="call_tool",
        rationale="检索定义。",
        tool_name="search_knowledge",
        tool_arguments={"query": "什么是任务分派"},
    )

    first, _ = workflow._run_search_knowledge(state, decision)
    state["tool_calls"].append(first.model_dump(mode="json"))
    second, _ = workflow._run_search_knowledge(state, decision)

    assert workflow.knowledge_service.calls == 1
    assert first.structured_fields["evidence_cards"][0]["excerpt"]
    assert second.structured_fields["reused"] is True


def test_trace_schema_migration_adds_profile_and_event_columns(tmp_path: Path):
    engine = create_sqlite_engine(tmp_path / "legacy.db")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE trace_logs (trace_id TEXT PRIMARY KEY)"))
        connection.execute(
            text("CREATE TABLE session_archives (thread_id TEXT PRIMARY KEY)")
        )

    upgrade_schema(engine)

    with engine.begin() as connection:
        columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(trace_logs)")).fetchall()
        }
    assert {"model_profile", "model_calls", "context_events"} <= columns
    with engine.begin() as connection:
        archive_columns = {
            row[1]
            for row in connection.execute(
                text("PRAGMA table_info(session_archives)")
            ).fetchall()
        }
    assert {
        "context_summary",
        "context_summary_covered_seq_no",
        "context_summary_covered_request_id",
        "context_summary_version",
        "context_summary_updated_at",
    } <= archive_columns


def test_gateway_normalizes_langchain_tool_call_and_trace(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def invoke(self, messages):
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "query_logs",
                        "args": {"query": "ERROR"},
                        "id": "call-log-1",
                    }
                ],
                response_metadata={"request_id": "provider-request-1"},
                usage_metadata={"input_tokens": 12, "output_tokens": 4, "total_tokens": 16},
            )

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            assert kwargs["parallel_tool_calls"] is False
            assert kwargs["tool_choice"] == "auto"
            assert {tool.name for tool in tools} >= {"query_logs", "submit_final_answer"}
            return FakeRunnable()

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())
    turn = gateway.run_manager_turn(
        model_profile=settings.llm.profile_id,
        user_query="查询错误日志",
        project_context=settings.default_project_key,
        conversation_summary="",
        recent_messages=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        tool_catalog=[
            {
                "name": "query_logs",
                "description": "查询日志",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
            }
        ],
        executed_tools=[],
        context_events=[],
        continuation_artifact=None,
        current_goal=None,
        step_index=1,
        max_steps=5,
    )

    assert turn.decision is not None
    assert turn.decision.tool_call_id == "call-log-1"
    assert turn.context_events[0]["call_id"] == "call-log-1"
    assert turn.model_calls[0]["provider_request_id"] == "provider-request-1"
    assert turn.model_calls[0]["response_shape"]["parse_outcome"] == "valid_tool_call"
    assert turn.model_calls[0]["context_layout"] == {
        "prompt_layout_version": "context-layout-v2",
        "tool_manifest_version": "tech-support-tools-v1",
        "active_phase": "manager",
        "bound_tool_names": ["query_logs", "submit_final_answer"],
    }


def test_gateway_context_estimate_includes_agent_state_and_phase_tool_schema(
    app_settings, monkeypatch
):
    captured: list[list[object]] = []

    class FakeModel:
        def get_num_tokens_from_messages(self, messages):
            captured.append(messages)
            return sum(len(str(message.content)) for message in messages)

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    estimate = gateway.estimate_context_tokens(
        model_profile=settings.llm.profile_id,
        user_query="当前问题",
        project_context=settings.default_project_key,
        conversation_summary="已有摘要",
        recent_messages=[{"role": "user", "content": "历史问题"}],
        history_turns=None,
        runtime_context={},
        known_identifiers={"ticketId": "EVAL-TK1001"},
        time_range={},
        executed_tools=[],
        context_events=[],
        tool_catalog=[
            {
                "name": "get_business_context",
                "description": "查询业务上下文",
                "parameters": {
                    "type": "object",
                    "properties": {"ticketId": {"type": "string"}},
                    "required": ["ticketId"],
                    "additionalProperties": False,
                },
            }
        ],
        purpose="manager",
    )

    assert estimate > 0
    rendered = "\n".join(str(message.content) for message in captured[-1])
    assert "<session_memory>" in rendered
    assert "<agent_state>" in rendered
    assert "EVAL-TK1001" in rendered


def _run_gateway_manager_turn(gateway, settings, *, protocol_retries=1):
    return gateway.run_manager_turn(
        model_profile=settings.llm.profile_id,
        user_query="你可以干啥",
        project_context=settings.default_project_key,
        conversation_summary="",
        recent_messages=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        tool_catalog=[
            {
                "name": "query_logs",
                "description": "查询日志",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
            }
        ],
        executed_tools=[],
        context_events=[],
        continuation_artifact=None,
        current_goal=None,
        step_index=1,
        max_steps=5,
        protocol_retries=protocol_retries,
    )


def test_gateway_safely_finishes_visible_plain_text_and_redacts_shape(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    visible_answer = "我可以协助查询知识库、代码、业务上下文和日志。"

    class FakeRunnable:
        def invoke(self, messages):
            return AIMessage(
                content=visible_answer,
                response_metadata={"request_id": "provider-plain", "finish_reason": "stop"},
                usage_metadata={"input_tokens": 12, "output_tokens": 8, "total_tokens": 20},
            )

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            assert kwargs["tool_choice"] == "auto"
            assert kwargs["parallel_tool_calls"] is False
            return FakeRunnable()

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = _run_gateway_manager_turn(gateway, settings)

    assert turn.decision is not None
    assert turn.decision.action == "finish"
    assert turn.decision.final_answer is not None
    assert turn.decision.final_answer.answer_text == visible_answer
    assert turn.decision.final_answer.intent_type == "unknown"
    assert turn.decision.final_answer.facts == []
    assert turn.context_events == []
    shape = turn.model_calls[0]["response_shape"]
    assert shape["parse_outcome"] == "plain_text_final"
    assert shape["content_present"] is True
    assert shape["content_length"] == len(visible_answer)
    assert shape["finish_reason"] == "stop"
    assert visible_answer not in json.dumps(shape, ensure_ascii=False)


def test_gateway_repairs_multiple_or_invalid_tool_calls_without_executing_them(
    app_settings, monkeypatch
):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def __init__(self):
            self.messages = []

        def invoke(self, messages):
            self.messages.append(messages)
            if len(self.messages) == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "query_logs", "args": {"query": "ERROR"}, "id": "call-one"},
                        {"name": "query_logs", "args": {"query": "WARN"}, "id": "call-two"},
                    ],
                    response_metadata={"request_id": "provider-multiple"},
                )
            return AIMessage(content="已直接完成说明。")

    runnable = FakeRunnable()

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            assert kwargs["tool_choice"] == "auto"
            return runnable

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = _run_gateway_manager_turn(gateway, settings)

    assert turn.decision is not None
    assert turn.decision.final_answer is not None
    assert turn.decision.final_answer.answer_text == "已直接完成说明。"
    assert turn.context_events == []
    assert len(runnable.messages) == 2
    assert turn.model_calls[0]["response_shape"]["parse_outcome"] == "multiple_tool_calls"
    assert turn.model_calls[0]["response_shape"]["protocol_repair_count"] == 0
    assert turn.model_calls[1]["response_shape"]["parse_outcome"] == "plain_text_final"
    assert turn.model_calls[1]["response_shape"]["protocol_repair_count"] == 1


def test_gateway_repairs_invalid_schema_and_unregistered_tool_calls(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    first_responses = [
        (
            AIMessage(
                content="",
                invalid_tool_calls=[
                    {
                        "name": "query_logs",
                        "args": "{",
                        "id": "invalid-json",
                        "error": "JSONDecodeError",
                    }
                ],
            ),
            "invalid_tool_call",
        ),
        (
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "unregistered_tool",
                        "args": {"query": "ERROR"},
                        "id": "unknown-tool",
                    }
                ],
            ),
            "unregistered_tool",
        ),
        (
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_final_answer",
                        "args": {"intent_type": "unknown"},
                        "id": "invalid-schema",
                    }
                ],
            ),
            "tool_schema_validation_error",
        ),
    ]

    for first_response, expected_outcome in first_responses:
        class FakeRunnable:
            def __init__(self):
                self.calls = 0

            def invoke(self, messages):
                self.calls += 1
                return first_response if self.calls == 1 else AIMessage(content="已安全收束。")

        runnable = FakeRunnable()

        class FakeModel:
            def bind_tools(self, tools, **kwargs):
                return runnable

            def get_num_tokens_from_messages(self, messages):
                return 20

        settings = app_settings.with_overrides(llm_remote_enabled=True)
        gateway = ManagerModelGateway(settings)
        monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

        turn = _run_gateway_manager_turn(gateway, settings)

        assert turn.decision is not None
        assert turn.context_events == []
        shape = turn.model_calls[0]["response_shape"]
        assert shape["parse_outcome"] == expected_outcome
        assert "args" not in shape
        assert "error" not in shape
        if expected_outcome == "invalid_tool_call":
            assert shape["invalid_tool_error_categories"] == ["malformed_arguments"]


def test_gateway_repairs_registered_tool_schema_error_before_execution(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "query_logs",
                            "args": {"query": 7},
                            "id": "wrong-query-type",
                        }
                    ],
                )
            return AIMessage(content="参数修复后直接安全收束。")

    runnable = FakeRunnable()

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            return runnable

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = _run_gateway_manager_turn(gateway, settings)

    assert runnable.calls == 2
    assert turn.context_events == []
    assert turn.decision is not None
    assert turn.decision.action == "finish"
    assert turn.model_calls[0]["response_shape"]["parse_outcome"] == (
        "tool_schema_validation_error"
    )
    assert turn.model_calls[1]["response_shape"]["parse_outcome"] == "plain_text_final"


def test_gateway_classifies_reasoning_only_response_and_retries_once(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, messages):
            self.calls += 1
            return AIMessage(
                content="",
                response_metadata={"request_id": f"provider-reasoning-{self.calls}"},
                usage_metadata={
                    "input_tokens": 10,
                    "output_tokens": 6,
                    "total_tokens": 16,
                    "output_token_details": {"reasoning": 6},
                },
            )

    runnable = FakeRunnable()

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            return runnable

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = _run_gateway_manager_turn(gateway, settings)

    assert turn.decision is None
    assert turn.failure_tag == "manager_empty_response"
    assert runnable.calls == 2
    assert [call["response_shape"]["parse_outcome"] for call in turn.model_calls] == [
        "reasoning_only",
        "reasoning_only",
    ]
    assert all(
        "reasoning_content" not in call["response_shape"]
        and "visible_content" not in call["response_shape"]
        and call["response_shape"]["content_length"] == 0
        for call in turn.model_calls
    )


def test_gateway_does_not_expose_reasoning_content_blocks(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    private_reasoning = "这一段隐藏推理绝不能显示或落库。"

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, messages):
            self.calls += 1
            return AIMessage(content=[{"type": "reasoning", "text": private_reasoning}])

    runnable = FakeRunnable()

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            return runnable

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = _run_gateway_manager_turn(gateway, settings)

    assert turn.decision is None
    assert turn.failure_tag == "manager_empty_response"
    assert runnable.calls == 2
    assert [call["response_shape"]["parse_outcome"] for call in turn.model_calls] == [
        "reasoning_only",
        "reasoning_only",
    ]
    assert private_reasoning not in json.dumps(turn.model_calls, ensure_ascii=False)


def test_gateway_classifies_private_reasoning_field_without_persisting_it(
    app_settings, monkeypatch
):
    from langchain_core.messages import AIMessage

    private_reasoning = "provider 私有推理不能进入用户答复或 trace。"

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, messages):
            self.calls += 1
            return AIMessage(
                content="",
                additional_kwargs={"reasoning_content": private_reasoning},
                response_metadata={"reasoning_content": private_reasoning},
            )

    runnable = FakeRunnable()

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            return runnable

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = _run_gateway_manager_turn(gateway, settings)

    assert turn.decision is None
    assert turn.failure_tag == "manager_empty_response"
    assert runnable.calls == 2
    assert all(
        call["response_shape"]["parse_outcome"] == "reasoning_only"
        for call in turn.model_calls
    )
    assert private_reasoning not in json.dumps(turn.model_calls, ensure_ascii=False)
    assert "reasoning_content" not in json.dumps(turn.model_calls, ensure_ascii=False)


def test_gateway_classifies_empty_and_non_message_responses(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    cases = [
        (AIMessage(content=""), "empty_response", "manager_empty_response"),
        ({"unexpected": "response"}, "unsupported_response_type", "manager_protocol_error"),
    ]

    for response, outcome, failure_tag in cases:
        class FakeRunnable:
            def __init__(self):
                self.calls = 0

            def invoke(self, messages):
                self.calls += 1
                return response

        runnable = FakeRunnable()

        class FakeModel:
            def bind_tools(self, tools, **kwargs):
                return runnable

            def get_num_tokens_from_messages(self, messages):
                return 20

        settings = app_settings.with_overrides(llm_remote_enabled=True)
        gateway = ManagerModelGateway(settings)
        monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

        turn = _run_gateway_manager_turn(gateway, settings)

        assert turn.decision is None
        assert turn.failure_tag == failure_tag
        assert runnable.calls == 2
        assert all(
            call["response_shape"]["parse_outcome"] == outcome
            for call in turn.model_calls
        )


def test_protocol_repair_stops_before_exceeding_input_budget(app_settings):
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    class FakeRunnable:
        def __init__(self):
            self.calls = 0

        def invoke(self, messages):
            self.calls += 1
            return AIMessage(content="")

    class FakeModel:
        def get_num_tokens_from_messages(self, messages):
            return 21 if sum(isinstance(item, SystemMessage) for item in messages) > 1 else 20

    profile = replace(app_settings.llm, input_budget_tokens=20)
    gateway = ManagerModelGateway(app_settings)
    runnable = FakeRunnable()
    response, parsed, calls = gateway._invoke_with_protocol_repair(
        runnable,
        [SystemMessage(content="稳定规则"), HumanMessage(content="当前问题")],
        model=FakeModel(),
        profile=profile,
        purpose="manager",
        timeout_seconds=None,
        context_tokens_before_trim=20,
        context_tokens_after_trim=20,
        structured_output_strategy="tool_call",
        allowed_tool_names={"query_logs"},
        tool_argument_schemas={
            "query_logs": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            }
        },
        protocol_retries=1,
    )

    assert response is not None
    assert parsed is not None
    assert parsed.failure_tag == "manager_empty_response"
    assert runnable.calls == 1
    assert calls[0]["response_shape"]["protocol_repair_skipped"] == "input_budget"


def test_final_gateway_allows_visible_text_with_auto_tool_choice(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def invoke(self, messages):
            return AIMessage(content="已根据当前工具结果生成简洁答复。")

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            assert [tool.name for tool in tools] == [
                "submit_final_answer",
                "request_more_evidence",
            ]
            assert kwargs["tool_choice"] == "auto"
            assert kwargs["parallel_tool_calls"] is False
            return FakeRunnable()

        def get_num_tokens_from_messages(self, messages):
            return 20

    native_profile = replace(
        app_settings.llm,
        structured_output_strategy="native_json_schema",
    )
    settings = app_settings.with_overrides(
        llm_remote_enabled=True,
        llm=native_profile,
        llm_profiles={**app_settings.llm_profiles, native_profile.profile_id: native_profile},
    )
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = gateway.run_final_turn(
        model_profile=settings.llm.profile_id,
        user_query="请总结已查询结果",
        project_context=settings.default_project_key,
        conversation_summary="",
        recent_messages=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        context_events=[],
        continuation_artifact=None,
    )

    assert turn.decision is not None
    assert turn.decision.final_answer is not None
    assert turn.decision.final_answer.answer_text == "已根据当前工具结果生成简洁答复。"
    assert turn.model_calls[0]["response_shape"]["parse_outcome"] == "plain_text_final"


def test_final_gateway_can_request_one_more_evidence_round(app_settings, monkeypatch):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def invoke(self, messages):
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "request_more_evidence",
                        "args": {
                            "reason": "缺少代码实现依据",
                            "missing_information": ["任务分派算法选择分支"],
                            "suggested_tool": "read_code",
                        },
                        "id": "request-more-1",
                    }
                ],
            )

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            assert [tool.name for tool in tools] == [
                "submit_final_answer",
                "request_more_evidence",
            ]
            return FakeRunnable()

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())

    turn = gateway.run_final_turn(
        model_profile=settings.llm.profile_id,
        user_query="任务分派算法怎么选",
        project_context=settings.default_project_key,
        conversation_summary="",
        recent_messages=[],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=[],
        context_events=[],
        continuation_artifact=None,
    )

    assert turn.decision is not None
    assert turn.decision.action == "request_more_evidence"
    assert turn.decision.suggested_tool == "read_code"
    assert turn.decision.missing_information == ["任务分派算法选择分支"]
    assert turn.model_calls[0]["response_shape"]["parse_outcome"] == "valid_tool_call"
    assert turn.model_calls[0]["final_context_shape"]["supported_evidence_count"] == 0


def test_final_gateway_uses_evidence_context_instead_of_replayed_tool_protocol(
    app_settings, monkeypatch
):
    from langchain_core.messages import AIMessage

    class FakeRunnable:
        def __init__(self):
            self.messages = []

        def invoke(self, messages):
            self.messages = messages
            if any(
                message.type == "tool"
                or message.type == "ai"
                and bool(getattr(message, "tool_calls", []))
                for message in messages
            ):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "read_code",
                            "args": {"query": "不应继续调用"},
                            "id": "stale-protocol-call",
                        }
                    ],
                )
            return AIMessage(content="任务分派算法会按已配置的优先级选择实现。")

    runnable = FakeRunnable()

    class FakeModel:
        def bind_tools(self, tools, **kwargs):
            assert [tool.name for tool in tools] == [
                "submit_final_answer",
                "request_more_evidence",
            ]
            assert kwargs["tool_choice"] == "auto"
            return runnable

        def get_num_tokens_from_messages(self, messages):
            return 20

    settings = app_settings.with_overrides(llm_remote_enabled=True)
    gateway = ManagerModelGateway(settings)
    monkeypatch.setattr(gateway, "_create_model", lambda profile: FakeModel())
    events = [
        {
            "type": "model_tool_call",
            "call_id": "call-code",
            "tool_name": "read_code",
            "arguments": {"query": "TicketRoutingPolicy"},
        },
        {
            "type": "tool_result",
            "call_id": "call-code",
            "result": {"summary": "命中算法实现"},
        },
    ]
    tools = [
        {
            "tool_name": "read_code",
            "summary": "读取 1 个代码片段。",
            "key_facts": ["优先级枚举决定实现分支。"],
            "key_evidence": [
                {
                    "source_ref": "code://TicketRoutingPolicy:13",
                    "snippet": "按 RoutingPriority 选择算法。",
                }
            ],
            "source_refs": [{"source_ref": "code://TicketRoutingPolicy:13"}],
            "structured_fields": {"executed": True},
        }
    ]

    turn = gateway.run_final_turn(
        model_profile=settings.llm.profile_id,
        user_query="啥是任务分派算法",
        project_context=settings.default_project_key,
        conversation_summary="",
        recent_messages=[{"role": "assistant", "content": "上一轮可见回答"}],
        runtime_context={},
        known_identifiers={},
        time_range={},
        executed_tools=tools,
        context_events=events,
        continuation_artifact=None,
    )

    assert turn.decision is not None
    assert turn.decision.final_answer is not None
    assert runnable.messages
    assert not any(
        message.type == "tool"
        or message.type == "ai"
        and bool(getattr(message, "tool_calls", []))
        for message in runnable.messages
    )
    assert any(
        message.type == "ai" and message.content == "上一轮可见回答"
        for message in runnable.messages
    )
    assert any(
        "<supported_evidence>" in str(message.content)
        for message in runnable.messages
    )
    assert len(turn.model_calls) == 1
    assert turn.model_calls[0]["response_shape"]["parse_outcome"] == "plain_text_final"


def test_openai_chat_completions_receives_reserved_output_tokens(app_settings, monkeypatch):
    captured: dict[str, object] = {}

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr("langchain_openai.ChatOpenAI", FakeChatOpenAI)
    gateway = ManagerModelGateway(app_settings)
    gateway._create_model(app_settings.llm)

    assert captured["max_tokens"] == app_settings.llm.reserve_output_tokens


def test_workflow_persists_manager_protocol_failure_not_manager_unavailable(app_settings):
    class EmptyManagerLLM:
        enabled = True

        def run_manager_turn(self, **context):
            return ModelTurn(
                decision=None,
                model_calls=[
                    {
                        "purpose": "manager",
                        "status": "succeeded",
                        "response_shape": {
                            "parse_outcome": "reasoning_only",
                            "content_present": False,
                            "content_length": 0,
                            "reasoning_tokens": 9,
                        },
                    }
                ],
                context_events=[],
                continuation_artifact={},
                reasoning_items=[],
                failure_tag="manager_empty_response",
            )

    app = create_app(app_settings)
    with TestClient(app) as client:
        app.state.workflow.llm_service = EmptyManagerLLM()
        response = client.post(
            "/api/v1/chat",
            json={"request_id": "req-manager-protocol", "user_query": "你可以干啥"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert "未执行工具查询" in payload["answer_text"]
        trace = client.get(f"/api/v1/traces/{payload['trace_id']}").json()
        assert trace["failure_tag"] == "manager_empty_response"
        assert trace["model_calls"][0]["response_shape"]["parse_outcome"] == "reasoning_only"


def test_workflow_keeps_citations_when_final_turn_returns_plain_text(app_settings):
    class PlainTextFinalLLM:
        enabled = True

        def run_manager_turn(self, **context):
            if not context["executed_tools"]:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先查询错误日志。",
                    tool_name="query_logs",
                    tool_arguments={"query": "ERROR", "level": "ERROR", "limit": 5},
                )
            return ManagerDecisionSchema(action="finish", rationale="工具证据已获取。")

        def run_final_turn(self, **context):
            return ModelTurn(
                decision=ManagerDecisionSchema(
                    action="finish",
                    rationale="模型直接返回可见最终文本。",
                    final_answer=FinalAnswerDraftSchema(
                        intent_type="unknown",
                        facts=[],
                        inferences=[],
                        open_questions=[],
                        next_steps=[],
                        answer_text="已根据已查询到的日志给出简要说明。",
                    ),
                ),
                model_calls=[],
                context_events=[],
                continuation_artifact={},
                reasoning_items=[],
            )

    app = create_app(app_settings)
    with TestClient(app) as client:
        app.state.workflow.llm_service = PlainTextFinalLLM()
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-final-plain-text",
                "user_query": "查询最近5条错误日志，并分析原因。",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["answer_text"] == "已根据已查询到的日志给出简要说明。"
        assert payload["facts"] == []
        assert payload["citations"]


def test_tool_loop_guard_hands_existing_evidence_to_final_agent(app_settings):
    class RepeatingCodeLLM:
        enabled = True

        def run_manager_turn(self, **context):
            return ManagerDecisionSchema(
                action="call_tool",
                rationale="继续检索同一实现。",
                tool_name="read_code",
                tool_arguments={
                    "path": "demo-service/src/main/java/com/example/support/TicketRoutingPolicy.java",
                    "start_line": 1,
                    "end_line": 20,
                },
            )

        def run_final_turn(self, **context):
            assert ContextAssembler.has_supported_evidence(context["executed_tools"])
            return ModelTurn(
                decision=ManagerDecisionSchema(
                    action="finish",
                    rationale="已基于现有代码证据收束。",
                    final_answer=FinalAnswerDraftSchema(
                        intent_type="rule_explanation",
                        facts=["已找到任务分派策略相关代码。"],
                        inferences=[],
                        open_questions=[],
                        next_steps=[],
                        answer_text="已根据现有代码证据完成分析。",
                    ),
                ),
                model_calls=[],
                context_events=[],
                continuation_artifact={},
                reasoning_items=[],
            )

    settings = app_settings.with_overrides(
        autonomous_agent_max_steps=4,
        autonomous_agent_max_calls_per_tool=1,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.workflow.llm_service = RepeatingCodeLLM()
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-tool-loop-final",
                "user_query": "请解释任务分派策略的代码实现。",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["answer_text"] == "已根据现有代码证据完成分析。"
        trace = client.get(f"/api/v1/traces/{payload['trace_id']}").json()
        assert [call["outcome"] for call in trace["tool_calls"]] == [
            "success",
            "blocked",
        ]
        assert any(
            item["node"] == "final_answer_agent"
            for item in trace["node_transitions"]
        )
        assert trace["failure_tag"] not in {
            "agent_execution_failed",
            "final_answer_unavailable",
        }


def test_workflow_routes_one_final_evidence_request_through_manager(app_settings):
    class EvidenceHandoffLLM:
        enabled = True

        def __init__(self):
            self.manager_calls = 0
            self.final_calls = 0
            self.saw_final_feedback = False

        def run_manager_turn(self, **context):
            self.manager_calls += 1
            executed_tools = context["executed_tools"]
            feedback = context["runtime_context"].get("final_evidence_request")
            if not executed_tools:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先查询工单上下文。",
                    tool_name="get_business_context",
                    tool_arguments={"ticketId": "TK1001"},
                )
            if feedback:
                self.saw_final_feedback = True
                assert feedback["suggested_tool"] == "read_code"
                return ManagerDecisionSchema(
                        action="call_tool",
                        rationale="按 final 指出的缺口补充代码依据。",
                        tool_name="read_code",
                        tool_arguments={
                            "path": "demo-service/src/main/java/com/example/support/TicketRoutingPolicy.java",
                            "start_line": 1,
                            "end_line": 20,
                        },
                )
            return ManagerDecisionSchema(
                action="finish",
                rationale="先交给 final 检查证据充分性。",
            )

        def run_final_turn(self, **context):
            self.final_calls += 1
            if self.final_calls == 1:
                return ModelTurn(
                    decision=ManagerDecisionSchema(
                        action="request_more_evidence",
                        rationale="缺少代码实现依据。",
                        missing_information=["任务分派算法选择分支"],
                        suggested_tool="read_code",
                    ),
                    model_calls=[],
                    context_events=[],
                    continuation_artifact={"response_id": "resp-final-must-not-leak"},
                    reasoning_items=[],
                )
            return ModelTurn(
                decision=ManagerDecisionSchema(
                    action="finish",
                    rationale="证据已经足够。",
                    final_answer=FinalAnswerDraftSchema(
                        intent_type="rule_explanation",
                        facts=["任务分派算法由配置和优先级共同选择。"],
                        inferences=[],
                        open_questions=[],
                        next_steps=[],
                        answer_text="任务分派算法会按照配置的优先级选择对应实现。",
                    ),
                ),
                model_calls=[],
                context_events=[],
                continuation_artifact={},
                reasoning_items=[],
            )

    app = create_app(app_settings)
    llm = EvidenceHandoffLLM()
    with TestClient(app) as client:
        app.state.workflow.llm_service = llm
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-final-evidence-handoff",
                "user_query": "任务分派算法怎么选择？",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["answer_text"] == "任务分派算法会按照配置的优先级选择对应实现。"
        assert llm.manager_calls == 3
        assert llm.final_calls == 2
        assert llm.saw_final_feedback
        trace = client.get(f"/api/v1/traces/{payload['trace_id']}").json()
        assert [call["tool_name"] for call in trace["tool_calls"]] == [
            "get_business_context",
            "read_code",
        ]
        final_transitions = [
            item
            for item in trace["node_transitions"]
            if item["node"] == "final_answer_agent"
        ]
        assert len(final_transitions) == 2
        assert final_transitions[0]["payload"]["handoff_accepted"] is True
        assert trace["failure_tag"] is None


def test_workflow_limits_repeated_final_evidence_requests(app_settings):
    class RepeatedHandoffLLM:
        enabled = True

        def run_manager_turn(self, **context):
            if not context["executed_tools"]:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先查询知识库。",
                    tool_name="search_knowledge",
                    tool_arguments={"query": "任务分派算法", "limit": 1},
                )
            return ManagerDecisionSchema(action="finish", rationale="进入 final。")

        def run_final_turn(self, **context):
            return ModelTurn(
                decision=ManagerDecisionSchema(
                    action="request_more_evidence",
                    rationale="仍希望补证据。",
                    missing_information=["更多实现细节"],
                    suggested_tool="read_code",
                ),
                model_calls=[],
                context_events=[],
                continuation_artifact={},
                reasoning_items=[],
            )

    app = create_app(app_settings)
    with TestClient(app) as client:
        app.state.workflow.llm_service = RepeatedHandoffLLM()
        response = client.post(
            "/api/v1/chat",
            json={
                "request_id": "req-final-evidence-limit",
                "user_query": "任务分派算法怎么选择？",
            },
        )

        assert response.status_code == 200
        trace = client.get(f"/api/v1/traces/{response.json()['trace_id']}").json()
        assert trace["failure_tag"] == "final_evidence_request_limit_reached"
        assert sum(
            item["node"] == "final_answer_agent"
            for item in trace["node_transitions"]
        ) == 2


def test_replay_marks_retired_tools_as_not_replayable():
    class Repository:
        @staticmethod
        def get_trace(trace_id):
            assert trace_id == "trace-retired"
            return SimpleNamespace(
                tool_calls=[
                    {
                        "tool_name": "search_code",
                        "summary": "读取 1 个代码片段。",
                        "source_refs": [],
                        "replay_key": {"query": "TicketRoutingPolicy"},
                    }
                ]
            )

    workflow = object.__new__(AgentWorkflow)
    workflow.repository = Repository()

    comparisons = workflow.replay_trace("trace-retired")

    assert comparisons == [
        {
            "tool_name": "search_code",
            "source_ref": None,
            "old_summary": "读取 1 个代码片段。",
            "new_summary": "当前版本不支持该历史工具，无法回放。",
            "changed": True,
        }
    ]
