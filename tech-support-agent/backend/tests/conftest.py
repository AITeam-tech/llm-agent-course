from __future__ import annotations

from datetime import datetime
from pathlib import Path
import warnings
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

warnings.filterwarnings(
    "ignore",
    message=r"Using `httpx` with `starlette\.testclient` is deprecated",
)
warnings.filterwarnings(
    "ignore",
    message=r"The default value of `allowed_objects` will change in a future version",
)

from tech_support_agent.app import create_app
from tech_support_agent.config import Settings
from tech_support_agent.repository import tokenize
from tech_support_agent.schemas import FinalAnswerDraftSchema, ManagerDecisionSchema


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def test_environment(monkeypatch: pytest.MonkeyPatch):
    """Supply deterministic, non-sensitive configuration for every test."""
    values = {
        "LLM_API_KEY": "test-llm-key",
        "CODE_ROOT": "/tmp/demo-source",
        "DATA_DIR": "/tmp/test-agent-data",
        "SQLITE_PATH": "/tmp/test-agent-data/agent.db",
        "CHECKPOINT_PATH": "/tmp/test-agent-data/checkpoints.db",
        "LLM_API_PROVIDER": "test-provider",
        "LLM_MODEL_ID": "test-model",
        "LLM_BASE_URL": "https://example.test/v1",
        "LLM_REMOTE_ENABLED": "false",
        "ELASTICSEARCH_URL": "http://fake-es.local:9200",
        "ELASTICSEARCH_USERNAME": "",
        "ELASTICSEARCH_PASSWORD": "",
        "LOG_MCP_ENABLED": "true",
        "LOG_MCP_SERVER_NAME": "test-log-mcp",
        "LOG_MCP_URL": "http://test-log-mcp.local/mcp",
        "LOG_MCP_REQUEST_TIMEOUT_SECONDS": "20",
        "TABLESTORE_ACCESS_KEY_ID": "test-access-key-id",
        "TABLESTORE_ACCESS_KEY_SECRET": "test-access-key-secret",
        "TABLESTORE_OTS_ENDPOINT": "https://test.cn-beijing.ots.aliyuncs.com",
        "TABLESTORE_INSTANCE_NAME": "test-instance",
        "MEMORY_ENABLED": "false",
        "MEMORY_STORE_NAME": "test_memory_store",
        "MEMORY_APP_ID": "test-agent",
        "MEMORY_TENANT_ID": "test-tenant",
        "MEMORY_AGENT_ID": "test_agent",
        "DEFAULT_PROJECT_KEY": "demo-project",
        "DEPLOYMENT_ENV": "test",
        "DEFAULT_LOG_REGION_ID": "test-region",
        "DEFAULT_LOG_PROJECT": "demo-log-project",
        "LOGSTORE_MAIN": "demo-service",
        "LOGSTORE_MQ": "demo-service-mq",
        "LOGSTORE_SCHEDULE": "demo-service-schedule",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


class ScriptedManagerLLM:
    """Deterministic test double for provider-native manager tool calls.

    Production never imports this class. It gives API tests a predictable model
    response while preserving the real manager/tool loop and executor checks.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.enabled = False

    def run_manager_turn(self, **context: Any) -> ManagerDecisionSchema:
        query = context["user_query"]
        executed_tools = context["executed_tools"]
        tool_names = [item["tool_name"] for item in executed_tools]

        if not tool_names:
            if "没有任务分派" in query and "TK1001" not in query:
                return ManagerDecisionSchema(
                    action="ask_user",
                    rationale="缺少可定位的业务实体。",
                    clarification_question="请提供需要查询的工单或服务请求标识。",
                    missing_inputs=["ticketId/requestId"],
                )
            if "TK1001" in query:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先读取工单业务上下文。",
                    tool_name="get_business_context",
                    tool_arguments={"ticketId": "TK1001", "purpose": "确认任务分派状态"},
                )
            if "TK1002" in query or "错误日志" in query:
                return ManagerDecisionSchema(
                    action="call_tool",
                    rationale="先查询运行日志。",
                    tool_name="query_logs",
                    tool_arguments={
                        "ticketId": "TK1002" if "TK1002" in query else None,
                        "query": "ERROR",
                        "level": "ERROR",
                        "limit": 5 if "5" in query else 20,
                        "purpose": "定位错误原因",
                    },
                )
            return ManagerDecisionSchema(
                action="call_tool",
                rationale="先检索知识库证据。",
                tool_name="search_knowledge",
                tool_arguments={"query": query, "purpose": "回答用户问题", "limit": 3},
            )

        if "get_business_context" in tool_names and "grep_code" not in tool_names:
            return ManagerDecisionSchema(
                action="call_tool",
                rationale="补充规则实现证据。",
                tool_name="grep_code",
                tool_arguments={"query": "RoutingPriority", "limit": 3},
            )
        if "query_logs" in tool_names and "grep_code" not in tool_names:
            return ManagerDecisionSchema(
                action="call_tool",
                rationale="补充对应实现的代码证据。",
                tool_name="grep_code",
                tool_arguments={"query": "DemoWorkflowSummaryJob", "limit": 3},
            )
        if "get_business_context" in tool_names and "read_code" not in tool_names:
            return ManagerDecisionSchema(
                action="call_tool",
                rationale="读取任务分派算法实现以验证完整上下文。",
                tool_name="read_code",
                tool_arguments={
                    "path": "demo-service/src/main/java/com/example/support/TicketRoutingPolicy.java",
                    "start_line": 1,
                    "end_line": 40,
                },
            )
        if "query_logs" in tool_names and "read_code" not in tool_names:
            return ManagerDecisionSchema(
                action="call_tool",
                rationale="读取任务异常处理实现以验证完整上下文。",
                tool_name="read_code",
                tool_arguments={
                    "path": "demo-service/src/main/java/com/example/support/DemoWorkflowSummaryJob.java",
                    "start_line": 120,
                    "end_line": 160,
                },
            )

        facts = [
            fact
            for item in executed_tools
            for fact in item.get("key_facts", [])
        ][:6]
        joined_facts = " ".join(facts)
        if "TK1001" in query:
            intent_type = "rule_explanation"
            inferences = ["业务状态和规则实现共同表明任务分派被规则阻断。"]
        elif "TK1002" in query or "错误日志" in query:
            intent_type = "troubleshooting"
            inferences = ["日志中的 TASK_TIMEOUT 表明下游调用超时。"] if "TASK_TIMEOUT" in joined_facts else []
        else:
            intent_type = "knowledge_qa"
            inferences = []
        return ManagerDecisionSchema(
            action="finish",
            rationale="已获得足够的工具证据。",
            final_answer=FinalAnswerDraftSchema(
                intent_type=intent_type,
                facts=facts,
                inferences=inferences,
                open_questions=[],
                next_steps=[],
                answer_text="已根据工具返回的证据完成分析。",
            ),
        )


class FakeElasticsearchIndices:
    def __init__(self, parent: "FakeElasticsearch"):
        self.parent = parent

    def exists(self, *, index: str) -> bool:
        return index in self.parent._docs

    def create(
        self,
        *,
        index: str,
        mappings: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
    ) -> None:
        self.parent._docs.setdefault(index, {})

    def delete(self, *, index: str) -> None:
        self.parent._docs.pop(index, None)
        for alias in self.parent._aliases.values():
            alias.pop(index, None)

    def exists_alias(self, *, name: str) -> bool:
        return bool(self.parent._aliases.get(name))

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {
            index: {"aliases": {name: metadata}}
            for index, metadata in self.parent._aliases.get(name, {}).items()
        }

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        for action in actions:
            if "remove" in action:
                payload = action["remove"]
                self.parent._aliases.get(payload["alias"], {}).pop(payload["index"], None)
            if "add" in action:
                payload = action["add"]
                self.parent._aliases.setdefault(payload["alias"], {})[payload["index"]] = {
                    key: value
                    for key, value in payload.items()
                    if key not in {"index", "alias"}
                }

    def get(self, *, index: str) -> dict[str, Any]:
        prefix = index.rstrip("*")
        return {
            name: {"settings": {"index": {}}}
            for name in self.parent._docs
            if name.startswith(prefix)
        }


class FakeElasticsearch:
    def __init__(self, url: str, **kwargs: Any):
        self.url = url
        self.kwargs = kwargs
        self._docs: dict[str, dict[str, dict[str, Any]]] = {}
        self._aliases: dict[str, dict[str, dict[str, Any]]] = {}
        self.indices = FakeElasticsearchIndices(self)

    def info(self) -> dict[str, Any]:
        return {"cluster_name": "fake-es"}

    def bulk(self, *, operations: list[dict[str, Any]], refresh: bool = False) -> None:
        for index in range(0, len(operations), 2):
            action = operations[index]["index"]
            document = operations[index + 1]
            bucket = self._docs.setdefault(action["_index"], {})
            bucket[action["_id"]] = document

    def delete_by_query(
        self,
        *,
        index: str,
        query: dict[str, Any],
        conflicts: str,
        refresh: bool,
    ) -> None:
        source_uris = set(query.get("terms", {}).get("source_uri", []))
        for bucket in self._buckets(index):
            for doc_id, document in list(bucket.items()):
                if document.get("source_uri") in source_uris:
                    bucket.pop(doc_id, None)

    def count(self, *, index: str) -> dict[str, int]:
        return {"count": sum(len(bucket) for bucket in self._buckets(index))}

    def search(
        self,
        *,
        index: str,
        size: int,
        query: dict[str, Any] | None = None,
        sort: list[dict[str, Any]] | None = None,
        retriever: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        docs = [item for bucket in self._buckets(index) for item in bucket.items()]
        if retriever:
            first_retriever = retriever["rrf"]["retrievers"][0]
            if "retriever" in first_retriever:
                first_retriever = first_retriever["retriever"]
            query = first_retriever["standard"]["query"]
        query = query or {"match_all": {}}
        if "multi_match" in query:
            search_query = query["multi_match"]["query"].lower()
            terms = tokenize(search_query)
            scored: list[tuple[float, str, dict[str, Any]]] = []
            for doc_id, doc in docs:
                haystack = f"{doc.get('title', '')} {doc.get('content', '')} {doc.get('body', '')}".lower()
                score = float(sum(1 for term in terms if term in haystack))
                if score <= 0 and search_query and search_query in haystack:
                    score = 1.0
                if score > 0:
                    scored.append((score, doc_id, doc))
            scored.sort(key=lambda item: (-item[0], item[1]))
            hits = [
                {"_id": doc_id, "_score": score, "_source": doc}
                for score, doc_id, doc in scored[:size]
            ]
            return {"hits": {"hits": hits}}

        must = query.get("bool", {}).get("must", [])
        multi_match = next(
            (clause["multi_match"] for clause in must if "multi_match" in clause),
            None,
        )
        if multi_match:
            search_query = multi_match["query"].lower()
            terms = tokenize(search_query)
            scored: list[tuple[float, str, dict[str, Any]]] = []
            for doc_id, doc in docs:
                haystack = " ".join(
                    str(doc.get(field, ""))
                    for field in ("title", "section_path", "content", "tags")
                ).lower()
                score = float(sum(1 for term in terms if term in haystack))
                if score > 0:
                    scored.append((score, doc_id, doc))
            scored.sort(key=lambda item: (-item[0], item[1]))
            return {
                "hits": {
                    "hits": [
                        {"_id": doc_id, "_score": score, "_source": doc}
                        for score, doc_id, doc in scored[:size]
                    ]
                }
            }

        filters = query.get("bool", {}).get("filter", [])
        filtered: list[tuple[str, dict[str, Any]]] = []
        for doc_id, doc in docs:
            if all(self._matches_filter(doc, clause) for clause in filters):
                filtered.append((doc_id, doc))
        if sort:
            filtered.sort(
                key=lambda item: item[1].get("created_at", ""),
                reverse=sort[0]["created_at"]["order"] == "desc",
            )
        hits = [
            {"_id": doc_id, "_score": 1.0, "_source": doc}
            for doc_id, doc in filtered[:size]
        ]
        return {"hits": {"hits": hits}}

    def _buckets(self, index: str) -> list[dict[str, dict[str, Any]]]:
        aliases = self._aliases.get(index)
        if aliases:
            return [self._docs.setdefault(name, {}) for name in aliases]
        return [self._docs.setdefault(index, {})]

    def _matches_filter(self, doc: dict[str, Any], clause: dict[str, Any]) -> bool:
        if "term" in clause:
            key, value = next(iter(clause["term"].items()))
            return doc.get(key) == value
        if "range" in clause:
            key, payload = next(iter(clause["range"].items()))
            raw_value = doc.get(key)
            if raw_value is None:
                return False
            value = datetime.fromisoformat(raw_value)
            gte = datetime.fromisoformat(payload["gte"])
            lte = datetime.fromisoformat(payload["lte"])
            if value.tzinfo is None:
                value = value.replace(tzinfo=gte.tzinfo)
            if gte.tzinfo is None:
                gte = gte.replace(tzinfo=value.tzinfo)
            if lte.tzinfo is None:
                lte = lte.replace(tzinfo=value.tzinfo)
            return gte <= value <= lte
        return True


class FakeRagModels:
    def __init__(self, config: Any):
        self.config = config

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._vector(query)

    def rerank(self, query: str, passages: list[str]) -> list[float]:
        terms = tokenize(query)
        return [float(sum(term in passage.lower() for term in terms)) for passage in passages]

    @staticmethod
    def _vector(text: str) -> list[float]:
        return [float((sum(map(ord, text)) % 997) / 997), 1.0]


class FakeCodexMCPToolClient:
    def __init__(self, server_name: str, server_config: Any, timeout_seconds: float):
        self.server_name = server_name
        self.server_config = server_config
        self.timeout_seconds = timeout_seconds

    def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        assert tool_name == "search_logs"
        query = arguments["query"]
        logstore = arguments["logstore"]
        rows = _fake_sls_rows(query, logstore)
        payload = {"data": rows, "error": False, "message": "success"}
        if "SELECT count(1) AS total" in query:
            payload["data"] = [{"__time__": "1783680329", "total": str(len(rows))}]
        return {"content": [{"type": "text", "text": json_dumps(payload)}], "isError": False}


def _fake_sls_rows(query: str, logstore: str) -> list[dict[str, Any]]:
    rows = {
        "demo-service-schedule": [
            {
                "__time__": "1783680329",
                "content": "【DemoWorkflowSummaryJob】任务执行完成, 共处理 1 个任务, taskId=T1002",
                "level": "INFO",
                "error_code": None,
                "ticketId": "TK1002",
                "requestId": "SR1002",
            },
            {
                "__time__": "1783680209",
                "content": "【DemoWorkflowSummaryJob】任务执行异常: downstream orchestrator timeout",
                "level": "ERROR",
                "error_code": "TASK_TIMEOUT",
                "ticketId": "TK1002",
                "requestId": "SR1002",
            },
            {
                "__time__": "1783680199",
                "content": "【DemoWorkflowTimingJob】策略执行时间记录任务执行异常",
                "level": "ERROR",
                "error_code": "STRATEGY_TIME_RECORD_FAILED",
                "ticketId": "TK1002",
                "requestId": "SR1002",
            },
            {
                "__time__": "1783680189",
                "content": "【DemoWorkflowOrderJob】策略执行异常 id=S1002",
                "level": "ERROR",
                "error_code": "STRATEGY_EXEC_FAILED",
                "ticketId": "TK1002",
                "requestId": "SR1002",
            },
        ],
        "demo-service": [
            {
                "__time__": "1783676000",
                "content": "assignment skipped because missing_device_authorization",
                "level": "WARN",
                "error_code": "ASSIGNMENT_RULE_BLOCKED",
                "ticketId": "TK1001",
                "requestId": "SR1001",
            },
            {
                "__time__": "1783680179",
                "content": "工单状态同步失败: downstream service unavailable",
                "level": "ERROR",
                "error_code": "CASE_SYNC_FAILED",
                "ticketId": "TK1002",
                "requestId": "SR1002",
            },
            {
                "__time__": "1783680169",
                "content": "工单记录任务执行异常: retry exhausted",
                "level": "ERROR",
                "error_code": "SUPPORT_TICKET_TASK_FAILED",
                "ticketId": "TK1002",
                "requestId": "SR1002",
            },
        ],
        "demo-service-mq": [],
    }.get(logstore, [])
    lowered = query.lower()
    filtered = []
    for row in rows:
        haystack = f"{row.get('content', '')} {row.get('error_code', '')}".lower()
        tokens = _extract_query_tokens(lowered)
        if all(
            row.get("level", "").lower() == token
            if token in {"error", "warn", "info"}
            else token in haystack
            for token in tokens
        ):
            filtered.append(row)
    return filtered


def _extract_query_tokens(query: str) -> list[str]:
    statement = query.split("|", 1)[0]
    return [
        token.strip().strip('"').lower()
        for token in re.split(r"\band\b", statement, flags=re.IGNORECASE)
        if token.strip() and token.strip() != "*"
    ]


def json_dumps(payload: dict[str, Any]) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False)


def _write_demo_code_root(root: Path) -> Path:
    case_algorithm = (
        root
        / "demo-service"
        / "src"
        / "main"
        / "java"
        / "com"
        / "example"
        / "support"
        / "TicketRoutingPolicy.java"
    )
    case_algorithm.parent.mkdir(parents=True)
    case_algorithm.write_text(
        "\n".join(
            [
                "package com.example.support;",
                "",
                "public final class TicketRoutingPolicy {",
                "    enum RoutingPriority { HIGH, NORMAL }",
                "",
                "    String choose(RoutingPriority priority) {",
                "        return priority == RoutingPriority.HIGH",
                '            ? "priority-assignment" : "standard-assignment";',
                "    }",
                "}",
            ]
        ),
        encoding="utf-8",
    )
    schedule_job = case_algorithm.with_name("DemoWorkflowSummaryJob.java")
    schedule_job.write_text(
        "\n".join(
            [
                "package com.example.support;",
                "",
                "public final class DemoWorkflowSummaryJob {",
                "    void summarize() {",
                '        String status = "summary-ready";',
                "    }",
                "}",
            ]
        ),
        encoding="utf-8",
    )
    return root


@pytest.fixture()
def app_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("tech_support_agent.knowledge.Elasticsearch", FakeElasticsearch)
    monkeypatch.setattr("tech_support_agent.knowledge.LocalRagModels", FakeRagModels)
    monkeypatch.setattr("tech_support_agent.log_mcp.CodexMCPToolClient", FakeCodexMCPToolClient)
    monkeypatch.setattr("tech_support_agent.app.ManagerModelGateway", ScriptedManagerLLM)
    base_settings = Settings.from_yaml(base_dir=PROJECT_ROOT)
    demo_code_root = _write_demo_code_root(tmp_path / "demo-source")
    return base_settings.with_overrides(
        data_dir=tmp_path,
        sqlite_path=tmp_path / "agent.db",
        checkpoint_path=tmp_path / "checkpoints.db",
        code_root=demo_code_root,
        llm_remote_enabled=False,
        knowledge_backend="elastic",
        elasticsearch_url="http://fake-es.local:9200",
    )


@pytest.fixture()
def client(app_settings):
    settings = app_settings
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
