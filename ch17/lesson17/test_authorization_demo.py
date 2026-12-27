import unittest

from lesson17.authorization_demo import (
    ANOTHER_CALL,
    CALL,
    CONFIRM_WORDS,
    ORDER_C,
    OTHER_ORDER,
    make_demo,
    replay,
)


class AuthorizationTests(unittest.TestCase):
    def test_order_query_scopes_data_to_owner(self):
        rows = replay("query")["events"]
        self.assertEqual(rows["本人订单"]["order_tail"], "0624")
        self.assertEqual(set(rows["本人订单"]), {"status", "order_tail", "product", "order_status"})
        self.assertEqual(rows["他人订单"], rows["不存在"])
        self.assertEqual(rows["未核验通话"], rows["不存在"])
        self.assertEqual(set(rows["不存在"]), {"status", "reply"})

    def test_other_order_cannot_get_a_refund_prompt(self):
        service, _ = make_demo()
        self.assertEqual(service.prepare_refund(CALL, OTHER_ORDER), service.prepare_refund(CALL, "00999999"))
        self.assertEqual(service.application_count, 0)

    def test_rejections_leave_application_table_empty(self):
        cases = {
            "missing": ("没有待确认记录", "confirmation_unavailable"),
            "cross_call": ("另一通电话", "confirmation_unavailable"),
            "switch": ("收到上一笔的答复", "confirmation_unavailable"),
            "expired": ("收到答复", "expired"),
            "changed": ("收到答复", "order_changed"),
            "changed_status": ("收到答复", "order_changed"),
        }
        for case, (event, status) in cases.items():
            with self.subTest(case=case):
                result = replay(case)
                self.assertEqual(result["application_count"], 0)
                self.assertEqual(result["events"][event], {"status": status})

    def test_order_acknowledgement_does_not_submit_and_retry_reuses_receipt(self):
        result = replay("submit")
        events = result["events"]
        self.assertEqual(events["用户只核对订单"], {"status": "needs_explicit_confirmation"})
        first = events["明确确认提交"]
        retry = events["同一确认再次送达"]
        self.assertEqual(first["receipt"], retry["receipt"])
        self.assertEqual((first["new_rows"], retry["new_rows"]), (1, 0))
        self.assertEqual(result["application_count"], 1)

    def test_simultaneous_confirmations_only_create_one_row(self):
        result = replay("concurrent")
        deliveries = [result["events"][f"送达 {index}"] for index in (1, 2)]
        self.assertEqual(deliveries[0]["receipt"], deliveries[1]["receipt"])
        self.assertEqual(sorted(row["new_rows"] for row in deliveries), [0, 1])
        self.assertEqual(result["application_count"], 1)

    def test_two_valid_calls_cannot_create_two_refund_applications_for_one_order(self):
        service, _ = make_demo()
        first = service.prepare_refund(CALL, ORDER_C)["confirmation_id"]
        second = service.prepare_refund(ANOTHER_CALL, ORDER_C)["confirmation_id"]
        self.assertEqual(service.confirm_refund(CALL, first, CONFIRM_WORDS[0])["status"], "accepted")
        self.assertEqual(service.confirm_refund(ANOTHER_CALL, first, CONFIRM_WORDS[0])["status"],
                         "confirmation_unavailable")
        self.assertEqual(service.confirm_refund(ANOTHER_CALL, second, CONFIRM_WORDS[0])["status"],
                         "already_requested")
        self.assertEqual(service.application_count, 1)
