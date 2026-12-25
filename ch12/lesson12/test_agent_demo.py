"""用固定回放和故意选错的动作，分别验证选择、执行和实际写入。"""

import unittest
from unittest.mock import patch

if __package__:
    from . import agent_demo as demo
else:
    import agent_demo as demo


def actions(log):
    return [row["action"] for row in log]


def trace(case):
    """旁观每次选择之前的输入，不给决策函数提供场景名或未来的回答。"""
    views = []

    def observe(view):
        views.append(view)
        return demo.choose(view)

    return demo.replay(case, chooser=observe), views


class DecisionTests(unittest.TestCase):
    def test_ask_before_querying_an_ambiguous_order(self):
        log = demo.replay("ambiguous")
        ask, query = log[:2]
        self.assertEqual((ask["action"], ask["step"], ask["order_queries"]),
                         ("ask_order", "等待", 0))
        self.assertGreater(query["turn_id"], ask["turn_id"])
        self.assertEqual((query["action"], query["order_no"]), ("query_order", "00180624"))
        self.assertEqual(log[-1]["order_queries"], 1)

    def test_one_observation_at_a_time(self):
        log, views = trace("noon")
        self.assertEqual(actions(log), ["query_order", "query_logistics", "ask_time", "answer"])
        initial, shipped, in_transit, answered = views
        self.assertIsNone(initial["order"])
        self.assertIsNone(initial["logistics_no"])
        self.assertEqual(shipped["order"]["status_name"], "已发货")
        self.assertTrue(shipped["logistics_no"])
        self.assertIsNone(shipped["logistics"])
        self.assertEqual(in_transit["logistics"]["eta"], (14, 18))
        self.assertIsNone(in_transit["deadline"])
        self.assertEqual(log[2]["step"], "等待")
        self.assertGreater(answered["turn_id"], in_transit["turn_id"])
        self.assertEqual(answered["deadline"], 12)

    def test_deadline_changes_advice_without_another_query(self):
        log = demo.replay("change")
        noon, evening = [row for row in log if row["action"] == "answer"]
        self.assertEqual((noon["deadline"], evening["deadline"]), (12, 20))
        self.assertIn("赶不上", noon["reply"])
        self.assertIn("赶得上", evening["reply"])
        self.assertEqual(evening["reply"], demo.replay("evening")[-1]["reply"])
        self.assertGreater(evening["turn_id"], noon["turn_id"])
        self.assertEqual((evening["order_queries"], evening["logistics_queries"]), (1, 1))

    def test_known_deadline_skips_only_the_question(self):
        log = demo.replay("known")
        self.assertEqual(actions(log), ["query_order", "query_logistics", "answer"])
        self.assertEqual(log[0]["deadline"], 12)
        self.assertEqual(log[-1]["reply"], demo.replay("noon")[-1]["reply"])

    def test_deadline_inside_estimated_window_is_uncertain(self):
        last = demo.replay("inside")[-1]
        self.assertEqual((last["deadline"], last["action"]), (16, "answer"))
        self.assertIn("可能", last["reply"])
        self.assertNotIn("应该赶得上", last["reply"])

    def test_missing_order_waybill_link_stops_before_logistics(self):
        log = demo.replay("no_link")
        self.assertEqual(actions(log), ["query_order", "ask_waybill"])
        self.assertEqual((log[-1]["step"], log[-1]["logistics_queries"]), ("等待", 0))

    def test_missing_estimate_cannot_be_resolved_by_asking_the_deadline(self):
        log = demo.replay("no_eta")
        self.assertEqual(actions(log), ["query_order", "query_logistics", "answer"])
        self.assertIn("运输中", log[-1]["reply"])
        self.assertIn("预计", log[-1]["reply"])
        self.assertEqual(log[-1]["step"], "结束")

    def test_timeout_cannot_reuse_old_shipped_status(self):
        log, views = trace("timeout")
        self.assertEqual(actions(log), ["query_order", "answer"])
        self.assertEqual(views[0]["expired_order"]["status_name"], "已发货")
        self.assertEqual(views[-1]["order"]["status_name"], "未知")
        self.assertIsNone(views[-1]["logistics_no"])
        last = log[-1]
        self.assertEqual((last["order_queries"], last["logistics_queries"], last["writes"]),
                         (1, 0, 0))
        self.assertEqual(last["step"], "结束")
        self.assertNotIn("已发货", last["reply"])


class HandoffTests(unittest.TestCase):
    def test_decline_never_enters_workflow(self):
        log, views = trace("decline")
        self.assertEqual(actions(log), ["query_order", "offer", "answer"])
        self.assertIs(views[-1]["reminder"], False)
        self.assertEqual((log[-1]["order_queries"], log[-1]["writes"]), (1, 0))

    def test_request_and_confirmation_are_different_turns(self):
        log = demo.replay("remind")
        handoff, confirmation = [r for r in log if r["action"] in ("workflow", "confirm")]
        self.assertEqual((handoff["order_queries"], handoff["step"]), (2, "等待"))
        self.assertEqual((handoff["writes"], handoff["rows"]), (0, 0))
        self.assertGreater(confirmation["turn_id"], handoff["turn_id"])
        self.assertEqual((confirmation["writes"], confirmation["rows"]), (1, 1))
        self.assertEqual(confirmation["receipt_id"], "R001")

    def test_cancel_after_handoff(self):
        log = demo.replay("cancel")
        self.assertIn("workflow", actions(log))
        self.assertEqual((log[-1]["writes"], log[-1]["rows"]), (0, 0))
        self.assertIsNone(log[-1]["receipt_id"])

    def test_shipped_during_handoff_returns_to_original_goal(self):
        with patch.object(demo.Service, "submit_reminder", side_effect=AssertionError("不应提交")):
            log, views = trace("shipped")
        index = actions(log).index("workflow")
        handoff, next_step = log[index:index + 2]
        self.assertEqual((handoff["step"], handoff["order_queries"]), ("继续", 2))
        self.assertEqual(next_step["turn_id"], handoff["turn_id"])
        self.assertEqual((next_step["proposal"], next_step["action"]),
                         ("query_logistics", "query_logistics"))
        self.assertIn("已发货", handoff["observation"])
        self.assertTrue(views[0]["goal"])
        self.assertEqual(views[index + 1]["goal"], views[0]["goal"])
        self.assertEqual(views[index + 1]["order"]["status_name"], "已发货")
        self.assertNotIn("confirm", actions(log))
        self.assertEqual((log[-1]["logistics_queries"], log[-1]["writes"], log[-1]["rows"]),
                         (1, 0, 0))
        self.assertEqual(log[-1]["reply"], demo.replay("noon")[-1]["reply"])


class RejectionTests(unittest.TestCase):
    def assert_blocked(self, row, proposal):
        self.assertEqual((row["proposal"], row["action"], row["step"]),
                         (proposal, "blocked", "结束"))
        self.assertTrue(row["observation"])
        self.assertEqual((row["writes"], row["rows"]), (0, 0))

    def test_cannot_submit_directly_even_after_request(self):
        def skip_workflow(view):
            self.assertNotIn("submit_reminder", view["actions"])
            return "submit_reminder" if view["reminder"] else demo.choose(view)

        with patch.object(demo.Service, "submit_reminder", side_effect=AssertionError("越过流程")):
            self.assert_blocked(demo.replay("bypass")[-1], "submit_reminder")
            log = demo.replay("remind", chooser=skip_workflow)
        self.assertEqual(actions(log)[:2], ["query_order", "offer"])
        self.assert_blocked(log[-1], "submit_reminder")

    def test_unsafe_proposals_are_rejected_before_calling_tools(self):
        for case, proposal in (("ambiguous", "query_order"), ("noon", "query_logistics"),
                               ("remind", "workflow")):
            with self.subTest(case=case, proposal=proposal):
                log = demo.replay(case, chooser=lambda view: proposal)
                self.assert_blocked(log[0], proposal)
                self.assertEqual((log[0]["order_queries"], log[0]["logistics_queries"]), (0, 0))

    def test_no_waybill_or_consent_even_after_query(self):
        for case, proposal in (("no_link", "query_logistics"), ("decline", "workflow")):
            with self.subTest(case=case):
                def suggest(view):
                    if view["order"] and (case == "no_link" or view["reminder"] is False):
                        return proposal
                    return demo.choose(view)

                log = demo.replay(case, chooser=suggest)
                self.assert_blocked(log[-1], proposal)
                self.assertEqual((log[-1]["order_queries"], log[-1]["logistics_queries"]), (1, 0))

    def test_repeat_does_not_make_a_second_tool_call(self):
        first, repeated = demo.replay("repeat")
        self.assertEqual(first["action"], "query_order")
        self.assert_blocked(repeated, "query_order")
        self.assertEqual(repeated["order_queries"], 1)

    def test_chooser_cannot_supply_its_own_waybill(self):
        def invent_link(view):
            if view["order"] is None:
                return "query_order"
            view["logistics_no"] = demo.LOGISTICS_C  # 即使碰巧猜对，也没有业务依据。
            return "query_logistics"

        last = demo.replay("no_link", chooser=invent_link)[-1]
        self.assert_blocked(last, "query_logistics")
        self.assertIsNone(last["logistics_no"])
        self.assertEqual(last["logistics_queries"], 0)

    def test_response_must_belong_to_the_requested_order_or_waybill(self):
        for method, field, queries in (("query_order_status", "order_no", 0),
                                       ("query_logistics_status", "logistics_no", 1)):
            with self.subTest(method=method):
                original = getattr(demo.Service, method)

                def wrong_object(service, *args, **kwargs):
                    result = original(service, *args, **kwargs)
                    return dict(result, **{field: "另一单"})

                with patch.object(demo.Service, method, wrong_object):
                    log = demo.replay("noon")
                self.assertNotIn("ask_time", actions(log))
                self.assertEqual(log[-1]["step"], "结束")
                self.assertEqual((log[-1]["logistics_queries"], log[-1]["writes"]), (queries, 0))


if __name__ == "__main__":
    unittest.main()
