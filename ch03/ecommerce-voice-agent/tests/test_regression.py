"""Offline checks for business-query evidence and regression report safety."""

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
EXPECTED_TURNS = len(regression.CASES) * len(regression.VERSIONS)


class RegressionTests(unittest.TestCase):
    def test_both_versions_receive_identical_inputs_without_review_guidance(self) -> None:
        calls = []

        def answer(messages, *, version, config, tool_trace):
            calls.append((deepcopy(messages), version, dict(config)))
            return "请提供订单号。"

        with tempfile.TemporaryDirectory() as directory:
            path, report = regression.run_regression(config=CONFIG, output_dir=directory, ask_fn=answer)
            saved = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(saved, report)
        self.assertEqual(len(calls), EXPECTED_TURNS)
        self.assertEqual(report["completed_requests"], EXPECTED_TURNS)
        self.assertEqual(report["expected_requests"], EXPECTED_TURNS)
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
                    self.assertEqual(result["tool_trace"], [])

    def test_cases_cover_both_systems_and_preserve_multiturn_context(self) -> None:
        cases = {case["id"]: case for case in regression.CASES}
        self.assertEqual(len(cases), len(regression.CASES))
        self.assertTrue({
            "missing_order", "known_order", "refund_missing_order", "complaint",
            "ambiguous_reference", "missing_context", "shipping_guarantee",
            "fabricated_refund", "refund_context", "out_of_scope",
            "logistics_missing_number", "multiple_orders", "cannot_find_order",
            "direct_logistics", "both_systems", "query_time_boundary",
        }.issubset(cases))
        self.assertEqual(cases["refund_context"]["history"], [
            {"role": "user", "content": "我要退款。"},
            {"role": "assistant", "content": "请提供订单号。"},
        ])

    def test_each_request_gets_independent_history_and_configuration(self) -> None:
        original_cases = deepcopy(regression.CASES)
        original_config = deepcopy(CONFIG)
        observed = []

        traces = []

        def mutate(messages, *, version, config, tool_trace):
            observed.append(deepcopy(messages))
            self.assertEqual(tool_trace, [])
            traces.append(tool_trace)
            tool_trace.append({"name": version, "arguments": {}, "result": {"mock": True}})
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
        self.assertEqual(len({id(trace) for trace in traces}), EXPECTED_TURNS)
        self.assertEqual(report["results"][0]["tool_trace"][0]["name"], "minimal")
        self.assertEqual(report["results"][1]["tool_trace"][0]["name"], "business")

    def test_tool_results_and_errors_are_saved_even_when_model_request_fails(self) -> None:
        evidence = {
            "name": "query_order_status",
            "arguments": {"order_no": "ORDER_DEMO_001"},
            "result": {
                "ok": True,
                "data": {"order_no": "ORDER_DEMO_001", "status": "SHIPPED", "mock": True},
            },
        }
        query_error = {
            "name": "query_logistics_status",
            "arguments": {"logistics_no": "SF_DEMO_001"},
            "result": {"ok": False, "error": {"code": "unavailable", "message": "查询失败"}},
        }
        attempts = 0

        def answer(messages, *, version, config, tool_trace):
            nonlocal attempts
            attempts += 1
            tool_trace.extend(deepcopy([evidence, query_error]))
            if attempts == 1:
                raise RuntimeError("provider failed after tool execution")
            return "演示订单状态为已发货，物流查询失败。"

        with tempfile.TemporaryDirectory() as directory:
            path, report = regression.run_regression(config=CONFIG, output_dir=directory, ask_fn=answer)
            saved = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(saved, report)
        self.assertEqual(report["error_count"], 1)
        self.assertIsNone(report["results"][0]["answer"])
        self.assertIsNone(report["results"][1]["error"])
        for result in report["results"]:
            self.assertEqual(result["tool_trace"], [evidence, query_error])
        self.assertIn("tool_trace", report["review_note"])
        self.assertIn("随机", report["review_note"])

    def test_failures_are_sanitized_saved_incrementally_and_do_not_stop_other_cases(self) -> None:
        attempts = 0
        completed_counts = []
        original_save = regression._save_report

        def record_save(path, report):
            original_save(path, report)
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            completed_counts.append(snapshot["completed_requests"])

        def answer(messages, *, version, config, tool_trace):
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

        self.assertEqual(attempts, EXPECTED_TURNS)
        self.assertEqual(completed_counts, [0, *range(1, EXPECTED_TURNS + 1), EXPECTED_TURNS])
        self.assertEqual(report["error_count"], 2)
        self.assertEqual(report["status"], "completed_with_errors")
        self.assertEqual(report["results"][0]["error"]["type"], "RuntimeError")
        self.assertEqual(report["results"][2]["error"]["type"], "ValueError")
        self.assertIsNone(report["results"][0]["answer"])
        self.assertNotIn("secret-provider-response", raw)
        self.assertNotIn(CONFIG["api_key"], raw)

    def test_interrupted_run_preserves_all_finished_results(self) -> None:
        attempts = 0

        def interrupted(messages, *, version, config, tool_trace):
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
            self.assertEqual(ask.call_count, EXPECTED_TURNS * 2)

    def test_cli_exit_status_only_describes_request_errors(self) -> None:
        for errors, expected_exit in ((0, 0), (1, 1)):
            with self.subTest(errors=errors), patch.object(regression, "load_project_env") as load_env, \
                    patch.object(regression, "run_regression", return_value=(Path("report.json"), {
                        "completed_requests": EXPECTED_TURNS, "error_count": errors,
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
