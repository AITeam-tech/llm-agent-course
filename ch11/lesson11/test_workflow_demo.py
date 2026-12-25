"""验证顺序回放中的步骤、实际申请记录、答复。无需调用模型或真实订单接口。"""

import unittest
from unittest.mock import patch

if __package__:
    from .workflow_demo import ORDER_C, MockService, Receipt, Workflow, replay, transition
else:
    from workflow_demo import ORDER_C, MockService, Receipt, Workflow, replay, transition


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.service = MockService()
        self.flow = Workflow(self.service)

    def test_two_different_yeses(self):
        self.assertEqual(transition("待核单", "对"), ("查单中", "查单"))
        self.assertEqual(transition("待确认", "对"), ("提交中", "提交"))
        self.flow.answer(22, 21, "对")
        self.assertEqual(self.flow.pending_action_resource_id, "ORDER_C")
        self.assertEqual(self.service.writes, 0)
        self.flow.answer(23, 22, "对")
        before, after = self.flow.log[-2:]
        self.assertEqual((before["confirmed_turn"], before["order_no"], before["writes"]),
                         (23, "00180624", 0))
        saved = self.service.applications[before["operation_id"]]
        self.assertEqual((saved.order_no, saved.receipt_id), (ORDER_C, after["receipt_id"]))
        self.assertIn("已经受理", after["reply"])

    def test_skip_steps_is_blocked(self):
        self.flow.submit()  # 尚无订单依据，模拟跳步工具调用
        self.flow.answer(22, 21, "对")
        self.flow.submit()  # 查到待发货，但用户还没确认提交
        self.assertEqual(self.service.writes, 0)
        self.assertEqual(self.flow.step, "待确认")

    def test_misdirected_or_duplicate_answer(self):
        self.flow.answer(22, 21, "对")
        self.flow.answer(23, 21, "对")  # 旧问题
        self.flow.answer(22, 22, "对")  # 旧轮次
        self.assertEqual(self.service.writes, 0)
        self.flow.answer(24, 22, "对")
        self.flow.answer(24, 22, "对")
        self.assertEqual(self.service.writes, 1)

    def test_mismatched_task_or_target(self):
        for field, wrong in (("pending_action", "改派"), ("pending_action_resource_id", "ORDER_B")):
            flow = Workflow(self.service)
            flow.answer(22, 21, "对")
            setattr(flow, field, wrong)
            flow.answer(23, 22, "对")
            self.assertEqual(flow.step, "已停止")
            self.assertEqual(self.service.writes, 0)

    def test_timeout_after_old_success(self):
        self.assertEqual(self.service.query_order_status(ORDER_C)["status_name"], "待发货")
        self.service.query_timeout = True
        self.flow.answer(22, 21, "对")
        self.flow.answer(23, 22, "对")
        self.assertEqual(self.service.writes, 0)
        self.assertIn("还没提交", self.flow.last_reply)
        self.assertEqual(replay("query_timeout")[-1]["step"], "查单失败")

    def test_query_must_match_order(self):
        wrong = {"order_no": "另一单", "status_name": "待发货"}
        with patch.object(self.service, "query_order_status", return_value=wrong):
            self.flow.answer(22, 21, "对")
        self.assertEqual(self.flow.step, "查单失败")
        self.assertIsNone(self.flow.pending_action)

    def test_shipped_before_query_or_before_submit(self):
        self.service.orders[ORDER_C] = "已发货"
        self.flow.answer(22, 21, "对")
        self.assertEqual((self.flow.step, self.service.writes), ("已发货", 0))
        row = replay("shipped")[-1]
        self.assertEqual((row["writes"], row["rows"], row["receipt_id"]), (1, 0, None))
        self.assertIn("已经发货", row["reply"])
        self.assertIn("没有受理", row["reply"])

    def test_change_and_cancel_invalidate_confirmation(self):
        for case, step in (("change", "待选单"), ("cancel", "已取消")):
            row = replay(case)[-1]
            self.assertEqual((row["step"], row["writes"], row["rows"]), (step, 0, 0))
            self.assertIsNone(row["pending_action"])
            self.assertIsNone(row["pending_action_resource_id"])
            self.assertIsNone(row["operation_id"])

    def test_duplicate_delivery_returns_original_receipt(self):
        original = self.service.submit_reminder(ORDER_C, "op-23")
        self.service.orders[ORDER_C] = "已发货"  # 受理后发货，不影响确认原结果
        self.assertEqual(self.service.submit_reminder(ORDER_C, "op-23"), original)
        self.assertEqual(len(self.service.applications), 1)
        with self.assertRaises(ValueError):
            self.service.submit_reminder("另一单", "op-23")
        first, second = replay("duplicate")[-2:]
        self.assertEqual((second["writes"], second["rows"]), (2, 1))
        self.assertIn(first["receipt_id"], second["event"])

    def test_lost_receipt_is_not_rejection(self):
        pending, found = replay("lost")[-2:]
        self.assertEqual((pending["rows"], pending["receipt_id"]), (1, None))
        self.assertEqual(pending["step"], "待核实")
        self.assertIn("不能确认", pending["reply"])
        self.assertEqual(found["operation_id"], pending["operation_id"])
        self.assertEqual((found["writes"], found["rows"], found["receipt_id"]), (1, 1, "R001"))

    def test_missing_or_mismatched_receipt_remains_unknown(self):
        self.service.lose_receipt = True
        self.flow.answer(22, 21, "对")
        self.flow.answer(23, 22, "对")
        for receipt in (None, Receipt("另一单", "op-23", "R001"),
                        Receipt(ORDER_C, "另一操作", "R001"), Receipt(ORDER_C, "op-23", "")):
            with patch.object(self.service, "lookup_reminder", return_value=receipt):
                self.flow.reconcile()
            self.assertEqual(self.flow.step, "待核实")
            self.assertIsNone(self.flow.receipt_id)
            self.assertEqual(self.service.writes, 1)

    def test_replay_only_changes_generation(self):
        first, interrupted, repeated = replay("repeat")[-3:]
        self.assertEqual(first, replay("normal")[-1])
        self.assertEqual(interrupted["reply"], "")
        self.assertEqual((first["generation_id"], repeated["generation_id"]), (5, 6))
        for field in ("reply", "operation_id", "receipt_id", "writes", "rows"):
            self.assertEqual(first[field], repeated[field])


if __name__ == "__main__":
    unittest.main()
