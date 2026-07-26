from __future__ import annotations


ASSIGNMENT_RULE_LABELS = {
    "missing_device_authorization": "设备授权未完成，工单不能进入自动任务分派",
    "concurrent_capacity_reached": "并发处理配额已满，工单需要等待下一轮任务调度",
    "manual_triage_required": "复核标记命中人工复核，工单进入人工处理队列而不是自动任务分派",
}


def explain_assignment_rule(rule_code: str) -> str:
    return ASSIGNMENT_RULE_LABELS.get(rule_code, "当前规则编码未命中本地说明，请补充规则映射。")


def evaluate_assignment_status(
    *,
    ticket_status: str,
    assignment_status: str,
    assignment_rule: str,
) -> str:
    if assignment_status == "blocked":
        return (
            f"工单状态为 {ticket_status}，任务分派被阻断，阻断规则是"
            f" {explain_assignment_rule(assignment_rule)}"
        )
    if assignment_status == "assigned":
        return f"工单已完成任务分派，当前工单状态为 {ticket_status}。"
    return f"工单状态为 {ticket_status}，当前任务分派状态为 {assignment_status}。"
