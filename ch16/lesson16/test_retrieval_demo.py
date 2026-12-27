import unittest

from lesson16.retrieval_demo import build_index, load_rules, replay, retrieve


class ShippingRuleTests(unittest.TestCase):
    def test_ingestion_keeps_condition_and_deadline_together(self):
        rules = {rule.rule_id: rule for rule in load_rules()}
        balance = rules["presale_balance"]
        self.assertIn("没有单独公示", balance.text)
        self.assertIn("尾款支付成功后 7 天内", balance.text)
        self.assertIn("预售尾款时效", balance.source)

    def test_index_links_keywords_to_retrievable_rule_ids(self):
        index = build_index(load_rules())
        self.assertEqual(index.postings["尾款"], ["presale_balance"])
        self.assertEqual(index.postings["预售"], ["presale_notice", "presale_balance"])
        keyword, _, _ = retrieve("尾款", index)
        self.assertEqual(keyword, ["presale_balance"])
        self.assertEqual(index.rules[keyword[0]].product_type, "presale")

    def test_published_date_wins_even_when_payment_time_exists(self):
        result = replay("published")
        self.assertEqual(result["deadline"], "2026-12-30")
        self.assertIn("预售公示日期", result["evidence"]["source"])
        self.assertEqual(result["excluded"]["presale_balance"], "条款适用条件未满足")

    def test_unannounced_date_uses_final_payment_as_start(self):
        result = replay("balance")
        self.assertEqual(result["keyword_hits"], [])
        self.assertIn("presale_balance", result["semantic_hits"])
        self.assertEqual(result["deadline"], "2026-12-28T10:00:00+08:00")
        self.assertIn("预售尾款时效", result["evidence"]["source"])

    def test_highest_ranked_stock_rule_cannot_apply_to_presale(self):
        result = replay("filter")
        self.assertEqual(result["candidates"][0], "stock")
        self.assertEqual(result["excluded"]["stock"], "商品类型不符")
        self.assertNotIn("48", result["reply"])
        self.assertIn("预售尾款时效", result["evidence"]["source"])

    def test_missing_business_facts_or_rule_leave_the_date_empty(self):
        cases = {
            "unknown": "详情页是否单独公示发货日期",
            "no_payment": "尾款支付时间",
            "no_rule": "适用的发货规则",
        }
        for case, missing in cases.items():
            with self.subTest(case=case):
                result = replay(case)
                self.assertIsNone(result["deadline"])
                self.assertEqual(result["status"], "待发货")
                self.assertEqual(result["missing"], missing)
        self.assertIsNotNone(replay("no_payment")["evidence"])

    def test_short_question_uses_current_order_type(self):
        result = replay("custom")
        self.assertIn("标准定制", result["query"])
        self.assertIn("10 个工作日", result["reply"])
        self.assertIn("标准定制发货时效", result["evidence"]["source"])
        self.assertIsNone(result["deadline"])
