from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import utcnow
from .models import (
    SupportTicketRecord,
    SupportTicketNoteRecord,
    ServiceRequestRecord,
)


def seed_database(session: Session) -> None:
    has_ticket = session.execute(
        select(SupportTicketRecord.ticket_id).limit(1)
    ).scalar_one_or_none()
    if has_ticket:
        return

    now = utcnow()
    service_requests = [
        ServiceRequestRecord(
            request_id="SR1001",
            service_name="基础支持套餐A",
            status="awaiting_response",
            estimated_hours=6.0,
            resolved_hours=1.5,
            target_date="2026-07-15",
            updated_at=now,
        ),
        ServiceRequestRecord(
            request_id="SR1002",
            service_name="技术支持套餐B",
            status="automation_retrying",
            estimated_hours=12.0,
            resolved_hours=0.0,
            target_date="2026-07-03",
            updated_at=now,
        ),
    ]
    tickets = [
        SupportTicketRecord(
            ticket_id="TK1001",
            request_id="SR1001",
            requester_name="张三",
            status="pending_routing",
            assignment_status="blocked",
            assignment_rule="missing_device_authorization",
            assigned_to=None,
            summary="工单因设备授权未完成而未进入自动任务分派。",
            priority="medium",
            last_action="等待设备授权补齐",
            updated_at=now,
        ),
        SupportTicketRecord(
            ticket_id="TK1002",
            request_id="SR1002",
            requester_name="李四",
            status="task_retrying",
            assignment_status="assigned",
            assignment_rule="manual_triage_required",
            assigned_to="support_engineer_a",
            summary="工单已任务分派，但技术支持任务在调用外部任务编排时失败并重试。",
            priority="high",
            last_action="任务重试中",
            updated_at=now,
        ),
    ]
    notes = [
        SupportTicketNoteRecord(
            ticket_id="TK1001",
            request_id="SR1001",
            note_type="system",
            note_text="系统检测到设备授权缺失，暂停自动任务分派。",
            operator="system",
            created_at=now - timedelta(hours=3),
        ),
        SupportTicketNoteRecord(
            ticket_id="TK1002",
            request_id="SR1002",
            note_type="retry",
            note_text="任务下发失败，等待重试队列重新调度。",
            operator="support_engineer_a",
            created_at=now - timedelta(hours=1, minutes=20),
        ),
    ]
    session.add_all(service_requests + tickets + notes)


def seed_knowledge_documents() -> list[dict[str, object]]:
    now = utcnow().isoformat()
    return [
        {
            "document_id": "doc-log-window",
            "knowledge_base_id": "kb-tech-support",
            "department_id": "tech-support",
            "title": "日志查询时间范围规范",
            "source": "markdown",
            "version": "v1",
            "tags": ["log", "mcp", "规范"],
            "body": (
                "所有日志查询都必须带时间范围。MVP 默认不允许无界时间查询，"
                "默认时间窗口不超过最近 24 小时，避免高风险查询和上下文爆炸。"
            ),
            "updated_at": now,
        },
        {
            "document_id": "doc-session-trace",
            "knowledge_base_id": "kb-tech-support",
            "department_id": "tech-support",
            "title": "thread_id 与 trace_id 说明",
            "source": "markdown",
            "version": "v1",
            "tags": ["session", "trace"],
            "body": (
                "thread_id 用于多 session 隔离和会话恢复，trace_id 用于单次执行链路观测。"
                "同一个 thread_id 可以关联多个 trace_id。"
            ),
            "updated_at": now,
        },
        {
            "document_id": "doc-answer-contract",
            "knowledge_base_id": "kb-tech-support",
            "department_id": "tech-support",
            "title": "证据化回答输出规范",
            "source": "markdown",
            "version": "v1",
            "tags": ["answer", "schema"],
            "body": (
                "正式回答必须区分问题归类、事实、推断、待验证项、引用来源和下一步建议。"
                "事实只能来自知识库、代码、领域接口或日志证据。"
            ),
            "updated_at": now,
        },
    ]
