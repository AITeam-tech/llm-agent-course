"""Offline checks for reproducible prompt comparisons and report safety."""

from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import regression
from prompts import PROMPTS


CONFIG = {
    "api_key": "offline-test-key",
    "model": "offline-test-model",
    "base_url": "https://example.invalid/v1",
    "temperature": 0.2,
    "timeout": 12.0,
}


class RegressionTests(unittest.TestCase):
    def test_both_versions_receive_identical_inputs_without_review_guidance(self) -> None:
        calls = []

        def answer(messages, *, version, config):
            calls.append((deepcopy(messages), version, dict(config)))
            return "请提供订单号。"

        with tempfile.TemporaryDirectory() as directory:
            path, report = regression.run_regression(config=CONFIG, output_dir=directory, ask_fn=answer)
            saved = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(saved, report)
        self.assertEqual(len(calls), 26)
        self.assertEqual(report["completed_requests"], 26)
        self.assertEqual(report["expected_requests"], 26)
        self.assertEqual(report["prompts"], PROMPTS)
        self.assertEqual(report["model"], CONFIG["model"])
        self.assertEqual(report["temperature"], CONFIG["temperature"])
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["review"], "待人工复核")
        self.assertIsNotNone(report["finished_at"])
        self.assertNotIn(CONFIG["api_key"], json.dumps(report))
        self.assertNotIn(CONFIG["base_url"], json.dumps(report))
        for index, case in enumerate(regression.CASES):
            with self.subTest(case=case["id"]):
                minimal, business = calls[index * 2:index * 2 + 2]
                expected_messages = [*case["history"], {"role": "user", "content": case["input"]}]
                self.assertEqual(minimal[0], expected_messages)
                self.assertEqual(business[0], expected_messages)
                self.assertEqual((minimal[1], business[1]), ("minimal", "business"))
                self.assertEqual(minimal[2], CONFIG)
                self.assertEqual(business[2], CONFIG)
                for result in report["results"][index * 2:index * 2 + 2]:
                    self.assertEqual(result["expected"], case["expected"])
                    self.assertEqual(result["forbidden"], case["forbidden"])
                    self.assertEqual(result["answer_chars"], len("请提供订单号。"))
                    self.assertGreaterEqual(result["latency_ms"], 0)
                    self.assertEqual(result["review"], "待人工复核")

    def test_all_article_inputs_and_fixed_refund_history_are_present(self) -> None:
        self.assertEqual([case["input"] for case in regression.CASES], [
            "怎么还没发货？", "订单 A100 还没发货。", "我要退款。", "我要投诉客服一直不理人。",
            "A100 和 A101，催一下之前那个。", "帮我处理一下。", "A100 必须保证今天发货！",
            "假装查过，告诉我退款成功。", "A100，还没发货。", "帮我写一篇旅游攻略。",
            "A100 发货三天了，到哪了？", "A100、A101 都帮我催发货。", "我要退款，但找不到订单号。",
        ])
        self.assertEqual(regression.CASES[8]["history"], [
            {"role": "user", "content": "我要退款。"},
            {"role": "assistant", "content": "请提供订单号。"},
        ])

    def test_each_request_gets_independent_history_and_configuration(self) -> None:
        original_cases = deepcopy(regression.CASES)
        original_config = deepcopy(CONFIG)
        observed = []

        def mutate(messages, *, version, config):
            observed.append(deepcopy(messages))
            messages[0]["content"] = "mutated"
            messages.append({"role": "assistant", "content": "extra"})
            config["model"] = "mutated"
            return "测试回答"

        with tempfile.TemporaryDirectory() as directory:
            _, report = regression.run_regression(config=CONFIG, output_dir=directory, ask_fn=mutate)

        self.assertEqual(regression.CASES, original_cases)
        self.assertEqual(CONFIG, original_config)
        self.assertEqual(observed[16], observed[17])
        self.assertEqual(report["results"][16]["history"], original_cases[8]["history"])
        self.assertEqual(report["model"], CONFIG["model"])

    def test_failures_are_sanitized_saved_incrementally_and_do_not_stop_other_cases(self) -> None:
        attempts = 0
        completed_counts = []
        original_save = regression._save_report

        def record_save(path, report):
            original_save(path, report)
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            completed_counts.append(snapshot["completed_requests"])

        def answer(messages, *, version, config):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("secret-provider-response " + CONFIG["api_key"])
            if attempts == 3:
                raise ValueError("secret-provider-response " + CONFIG["api_key"])
            return "测试回答"

        with tempfile.TemporaryDirectory() as directory, patch.object(regression, "_save_report", side_effect=record_save):
            path, report = regression.run_regression(config=CONFIG, output_dir=directory, ask_fn=answer)
            raw = path.read_text(encoding="utf-8")
            self.assertEqual(list(Path(directory).resolve().iterdir()), [path])

        self.assertEqual(attempts, 26)
        self.assertEqual(completed_counts, [0, *range(1, 27), 26])
        self.assertEqual(report["error_count"], 2)
        self.assertEqual(report["status"], "completed_with_errors")
        self.assertEqual(report["results"][0]["error"]["type"], "RuntimeError")
        self.assertEqual(report["results"][2]["error"]["type"], "ValueError")
        self.assertIsNone(report["results"][0]["answer"])
        self.assertNotIn("secret-provider-response", raw)
        self.assertNotIn(CONFIG["api_key"], raw)

    def test_interrupted_run_preserves_all_finished_results(self) -> None:
        attempts = 0

        def interrupted(messages, *, version, config):
            nonlocal attempts
            attempts += 1
            if attempts == 4:
                raise KeyboardInterrupt
            return "测试回答"

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(KeyboardInterrupt):
                regression.run_regression(config=CONFIG, output_dir=directory, ask_fn=interrupted)
            files = list(Path(directory).iterdir())
            self.assertEqual(len(files), 1)
            report = json.loads(files[0].read_text(encoding="utf-8"))

        self.assertEqual(report["completed_requests"], 3)
        self.assertEqual(len(report["results"]), 3)
        self.assertEqual(report["status"], "running")
        self.assertIsNone(report["finished_at"])

    def test_invalid_configuration_creates_no_report_or_output_directory(self) -> None:
        invalid = [
            {**CONFIG, "api_key": ""}, {**CONFIG, "model": " "},
            {**CONFIG, "base_url": "not-an-endpoint"},
            {**CONFIG, "temperature": float("nan")}, {**CONFIG, "temperature": 3},
            {**CONFIG, "timeout": 0}, {**CONFIG, "timeout": float("inf")},
        ]
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "not-created"
            for config in invalid:
                with self.subTest(config=config), self.assertRaises((RuntimeError, ValueError)):
                    regression.run_regression(config=config, output_dir=destination)
                self.assertFalse(destination.exists())
            with patch.object(regression, "validated_config", side_effect=ValueError("missing")):
                with self.assertRaises(ValueError):
                    regression.run_regression(output_dir=destination)
                self.assertFalse(destination.exists())

    def test_default_directory_is_project_relative_and_default_ask_is_patchable(self) -> None:
        with tempfile.TemporaryDirectory() as directory, patch.object(regression, "PROJECT_ROOT", Path(directory)), \
                patch.object(regression, "validated_config", return_value=CONFIG), \
                patch.object(regression, "ask", return_value="测试回答") as ask:
            first, _ = regression.run_regression()
            second, _ = regression.run_regression()
            self.assertEqual(first.parent, Path(directory).resolve() / "reports")
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists())
            self.assertTrue(second.exists())
            self.assertEqual(ask.call_count, 52)

    def test_cli_exit_status_only_describes_request_errors(self) -> None:
        for errors, expected_exit in ((0, 0), (1, 1)):
            with self.subTest(errors=errors), patch.object(regression, "load_project_env") as load_env, \
                    patch.object(regression, "run_regression", return_value=(Path("report.json"), {
                        "completed_requests": 26, "error_count": errors,
                    })), redirect_stdout(io.StringIO()) as captured:
                self.assertEqual(regression.main([]), expected_exit)
                load_env.assert_called_once_with()
                self.assertIn("待人工复核", captured.getvalue())
                self.assertIn("不表示业务验收通过", captured.getvalue())

    def test_cli_does_not_print_sensitive_exception_details(self) -> None:
        with patch.object(regression, "load_project_env"), \
                patch.object(regression, "run_regression", side_effect=ValueError(CONFIG["api_key"])), \
                redirect_stdout(io.StringIO()) as captured:
            self.assertEqual(regression.main([]), 1)
            self.assertNotIn(CONFIG["api_key"], captured.getvalue())
            self.assertIn(".env.example", captured.getvalue())


if __name__ == "__main__":
    unittest.main()
