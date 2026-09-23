from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from task_state import Event, InvalidEvent, RequestConflict, Store, TerminalSession, VersionConflict, next_question, parse_message


class TaskStateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = str(Path(self.directory.name) / "state.sqlite3")
        self.store = Store(self.path)
        self.owner, self.session = "demo-alice", "test"
        self.state = self.store.start(self.owner, self.session, ttl_seconds=100, now=1000)
        self.counter = 0

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()

    def apply(self, event, now=1001):
        self.counter += 1
        self.state = self.store.apply(self.owner, self.session, event, request_id=f"request-{self.counter}", expected_version=self.state.version, now=now)
        return self.state

    def message(self, text, now=1001):
        event = parse_message(text, self.state)
        self.assertIsNotNone(event)
        return self.apply(event, now)

    def ready(self):
        self.message("为什么还没发货")
        self.message("20260001")
        self.assertEqual(self.state.progress, "ready")

    def assert_tombstone(self, lifecycle):
        state = self.store.load(self.owner, self.session, now=1100)
        self.assertEqual(state.lifecycle, lifecycle)
        self.assertIsNone(state.selected_order_id)
        self.assertIsNone(state.verified_order_id)
        self.assertEqual(state.confirmed_fields, {})
        self.assertEqual(state.pending_fields, [])
        self.assertIsNone(state.pending_action)
        self.assertIsNone(state.pending_action_order_id)
        self.assertEqual(state.candidate_order_ids, [])
        self.assertEqual(state.task_goal, "")
        row = self.store.db.execute("SELECT payload FROM sessions WHERE owner_id=? AND session_id=?", (self.owner, self.session)).fetchone()
        self.assertEqual(row[0], "{}")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM receipts WHERE owner_id=? AND session_id=?", (self.owner, self.session)).fetchone()[0], 0)

    def test_multi_turn_does_not_repeat_confirmed_question(self):
        self.message("为什么还没发货")
        self.assertEqual(self.state.pending_fields, ["order_id"])
        self.assertIsNone(self.state.confirmed_fields["query_goal"]["order_id"])
        self.assertIn("订单号", next_question(self.state))
        self.message("20260001")
        self.assertEqual(self.state.pending_fields, [])
        self.assertEqual(self.state.pending_action, "query_shipping")
        self.assertEqual(self.state.pending_action_order_id, "20260001")
        self.assertEqual(self.state.confirmed_fields["query_goal"], {"value": "holding_reason", "order_id": "20260001", "source": "user"})
        self.assertNotIn("请提供", next_question(self.state))
        self.message("查询")
        self.assertEqual(self.state.progress, "completed")
        self.assertIsNone(self.state.pending_action)
        self.assertIn("仓库备货中", next_question(self.state))

    def test_order_first_asks_only_for_missing_goal(self):
        self.message("20260001")
        self.assertEqual(self.state.pending_fields, ["query_goal"])
        self.assertEqual(next_question(self.state), "想查预计发货时间，还是未发货原因？")

    def test_candidate_selection_and_old_candidate_rejected(self):
        self.message("为什么还没发货")
        self.message("列出订单")
        self.assertEqual(self.state.progress, "clarifying")
        self.assertEqual(self.state.candidate_order_ids, ["20260001", "20260002"])
        self.assertIn("第 1 笔 20260001", next_question(self.state))
        stale = parse_message("第一笔", self.state)
        self.message("列出订单")
        with self.assertRaises(InvalidEvent):
            self.apply(stale)
        self.message("第二笔")
        self.assertEqual(self.state.selected_order_id, "20260002")
        self.assertEqual(self.state.verified_order_id, "20260002")
        self.assertEqual(self.state.progress, "ready")

    def test_unknown_and_invalid_events_do_not_modify_state(self):
        self.assertIsNone(parse_message("那笔你自己猜吧", self.state))
        before = asdict(self.state)
        for event in [Event("nonsense"), Event("select_order", {"order_id": []}), Event("set_goal", {"value": "refund"}), Event("execute"), Event("list_orders", {"trusted": True})]:
            with self.assertRaises(InvalidEvent):
                self.apply(event)
        self.assertEqual(asdict(self.store.load(self.owner, self.session, now=1001)), before)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)

    def test_order_correction_clears_old_goal_and_pending_work(self):
        self.ready()
        self.message("改查订单20260002")
        self.assertEqual(self.state.verified_order_id, "20260002")
        self.assertEqual(self.state.confirmed_fields, {})
        self.assertEqual(self.state.pending_fields, ["query_goal"])
        self.assertIsNone(self.state.result)
        self.assertEqual(self.state.candidate_order_ids, [])
        self.assertIn("未发货原因", next_question(self.state))
        self.message("预计发货时间")
        self.message("查询")
        self.assertEqual(self.state.result["order_id"], "20260002")
        self.assertEqual(self.state.result["answer"], "后日 18:00 前")

    def test_identity_and_order_ownership_isolation(self):
        self.ready()
        bob = self.store.start("demo-bob", self.session, now=1000)
        self.assertIsNone(bob.verified_order_id)
        self.assertIsNone(self.store.load("another-owner", self.session, now=1001))
        bob = self.store.apply("demo-bob", self.session, Event("select_order", {"order_id": "20260001"}), request_id="bob-1", expected_version=0, now=1001)
        self.assertEqual(bob.selected_order_id, "20260001")
        self.assertIsNone(bob.verified_order_id)
        bob = self.store.apply("demo-bob", self.session, Event("select_order", {"order_id": "20260003"}), request_id="bob-2", expected_version=bob.version, now=1001)
        self.assertEqual(bob.verified_order_id, "20260003")
        self.assertEqual(self.store.load(self.owner, self.session, now=1001).verified_order_id, "20260001")

    def test_unverified_order_correction_invalidates_old_ready_action(self):
        self.ready()
        self.message("改查订单20260003")
        self.assertEqual(self.state.selected_order_id, "20260003")
        self.assertIsNone(self.state.verified_order_id)
        self.assertIsNone(self.state.pending_action)
        self.assertIsNone(self.state.pending_action_order_id)
        self.assertEqual(self.state.confirmed_fields, {})
        self.assertEqual(self.state.progress, "collecting")
        self.assertIn("未通过核验", next_question(self.state))
        with self.assertRaises(InvalidEvent):
            self.message("查询")
        self.message("99999999")
        self.assertIsNone(self.state.verified_order_id)
        self.assertIn("订单号", next_question(self.state))

    def test_cli_candidate_selection_requires_displayed_context(self):
        root = Path(__file__).resolve().parents[1]
        command = [sys.executable, str(root / "replay.py"), "--db", self.path, "--session", "choices"]
        first = subprocess.run(command + ["--message", "列出订单"], cwd=root, check=True, text=True, capture_output=True)
        old = json.loads(first.stdout)["state"]
        missing = subprocess.run(command + ["--message", "第一笔"], cwd=root, text=True, capture_output=True)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("实际展示", missing.stderr)
        second = subprocess.run(command + ["--message", "列出订单"], cwd=root, check=True, text=True, capture_output=True)
        fresh = json.loads(second.stdout)["state"]
        stale = subprocess.run(command + ["--message", "第一笔", "--candidate-set-id", old["candidate_set_id"], "--candidate-version", str(old["candidate_version"])], cwd=root, text=True, capture_output=True)
        self.assertEqual(stale.returncode, 2)
        self.assertIn("候选列表已变化", stale.stderr)
        selected = subprocess.run(command + ["--message", "第二笔", "--candidate-set-id", fresh["candidate_set_id"], "--candidate-version", str(fresh["candidate_version"])], cwd=root, check=True, text=True, capture_output=True)
        self.assertEqual(json.loads(selected.stdout)["state"]["verified_order_id"], "20260002")

    def test_pause_does_not_advance_and_resume_restores_progress(self):
        self.message("20260001")
        progress = self.state.progress
        self.message("暂停")
        version = self.state.version
        self.message("预计发货时间")
        self.assertEqual(self.state.lifecycle, "paused")
        self.assertEqual(self.state.progress, progress)
        self.assertEqual(self.state.version, version)
        self.assertNotIn("query_goal", self.state.confirmed_fields)
        self.assertIn("恢复", next_question(self.state))
        self.store.close()
        self.store = Store(self.path)
        self.state = self.store.load(self.owner, self.session, now=1001)
        self.message("恢复")
        self.assertEqual(self.state.progress, progress)
        self.assertEqual(self.state.pending_fields, ["query_goal"])
        self.message("预计发货时间")
        self.assertEqual(self.state.progress, "ready")

    def test_reopen_connection_restores_confirmed_fields(self):
        self.ready()
        before = asdict(self.state)
        self.store.close()
        self.store = Store(self.path)
        self.state = self.store.load(self.owner, self.session, now=1001)
        self.assertEqual(asdict(self.state), before)
        self.message("查询")
        self.assertEqual(self.state.progress, "completed")

    def test_independent_process_restores_state(self):
        # 每次 run 都启动全新 Python 进程，不能共享当前内存对象。
        root = Path(__file__).resolve().parents[1]
        command = [sys.executable, str(root / "replay.py"), "--db", self.path, "--session", "subprocess"]
        first = subprocess.run(command + ["--message", "为什么还没发货"], cwd=root, check=True, text=True, capture_output=True)
        self.assertEqual(json.loads(first.stdout)["state"]["pending_fields"], ["order_id"])
        second = subprocess.run(command + ["--message", "20260001"], cwd=root, check=True, text=True, capture_output=True)
        restored = json.loads(second.stdout)
        self.assertEqual(restored["state"]["progress"], "ready")
        self.assertEqual(restored["state"]["confirmed_fields"]["query_goal"]["value"], "holding_reason")
        self.assertNotIn("想查", restored["reply"])

    def test_expiration_precedes_receipts_and_applies_to_paused_state(self):
        self.ready()
        self.message("暂停")
        event = parse_message("暂停", self.state)
        with self.assertRaises(TerminalSession):
            self.store.apply(self.owner, self.session, event, request_id=f"request-{self.counter}", expected_version=0, now=1100)
        self.assert_tombstone("expired")
        self.assertEqual(self.store.start(self.owner, self.session, now=1200).lifecycle, "expired")

    def test_load_expires_and_does_not_extend_absolute_ttl(self):
        self.ready()
        original_expiry = self.state.expires_at
        self.store.start(self.owner, self.session, ttl_seconds=99999, now=1050)
        self.assertEqual(self.store.load(self.owner, self.session, now=1099).expires_at, original_expiry)
        self.assert_tombstone("expired")

    def test_purge_expires_only_due_sessions(self):
        self.message("暂停")
        self.store.start("demo-bob", "later", ttl_seconds=200, now=1000)
        self.assertEqual(self.store.purge_expired(now=1100), 1)
        self.assert_tombstone("expired")
        self.assertEqual(self.store.load("demo-bob", "later", now=1100).lifecycle, "active")
        self.assertEqual(self.store.purge_expired(now=1100), 0)

    def test_completion_requires_execution_and_clears_payload(self):
        with self.assertRaises(InvalidEvent):
            self.message("完成")
        self.ready()
        with self.assertRaises(InvalidEvent):
            self.message("完成")
        self.message("查询")
        self.message("完成")
        self.assert_tombstone("closed")
        with self.assertRaises(TerminalSession):
            self.message("20260002")
        self.assertEqual(self.store.start(self.owner, self.session, now=1001).lifecycle, "closed")

    def test_cancel_from_paused_state(self):
        self.ready()
        self.message("暂停")
        self.message("取消")
        self.assert_tombstone("closed")

    def test_version_conflict_and_idempotent_retry_returns_current_state(self):
        event = Event("set_goal", {"value": "holding_reason"})
        self.state = self.store.apply(self.owner, self.session, event, request_id="same", expected_version=0, now=1001)
        self.message("20260001")
        current = asdict(self.state)
        repeated = self.store.apply(self.owner, self.session, event, request_id="same", expected_version=0, now=1001)
        self.assertEqual(asdict(repeated), current)
        with self.assertRaises(RequestConflict):
            self.store.apply(self.owner, self.session, Event("pause"), request_id="same", expected_version=self.state.version, now=1001)
        with self.assertRaises(VersionConflict):
            self.store.apply(self.owner, self.session, Event("pause"), request_id="new", expected_version=0, now=1001)
        self.assertEqual(asdict(self.store.load(self.owner, self.session, now=1001)), current)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM receipts WHERE request_id='new'").fetchone()[0], 0)
        self.message("暂停")
        self.assertEqual(self.state.lifecycle, "paused")

    def test_query_retry_does_not_execute_twice(self):
        self.ready()
        calls = []
        original = self.store.orders.query
        def counting_query(*args):
            calls.append(args)
            return original(*args)
        self.store.orders.query = counting_query
        version = self.state.version
        first = self.store.apply(self.owner, self.session, Event("execute"), request_id="query", expected_version=version, now=1001)
        second = self.store.apply(self.owner, self.session, Event("execute"), request_id="query", expected_version=version, now=1001)
        self.assertEqual(asdict(first), asdict(second))
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
