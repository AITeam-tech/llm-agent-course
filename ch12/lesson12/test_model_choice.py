"""完全离线。用内存中的 HTTP 响应检查输入、观测回填和失败处理。"""
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

if __package__:
    from . import model_choice as demo
else:
    import model_choice as demo


def response(action):
    return io.BytesIO(json.dumps({"choices": [{"message": {"content": action}}]}).encode())


class ModelChoiceTests(unittest.TestCase):
    def setUp(self):
        self.settings = {"LESSON12_CHAT_URL": "http://localhost:8080/v1/chat/completions",
                         "LESSON12_MODEL": "demo"}
        settings = patch.object(demo, "environ", self.settings)
        opener = patch.object(demo, "urlopen")
        settings.start()
        self.http = opener.start()
        self.addCleanup(settings.stop)
        self.addCleanup(opener.stop)

    def test_preview_never_requests_or_reveals_later_turns(self):
        for args in ([], ["--case", "change", "--show-prompt"]):
            with redirect_stdout(io.StringIO()) as output:
                demo.main(args)
            messages = json.loads(output.getvalue())
            view = json.loads(messages[1]["content"])
            self.assertIsNone(view["order"])
            self.assertIsNone(view["deadline"])
            self.assertNotIn("中午", output.getvalue())
        self.http.assert_not_called()

    def test_requires_explicit_settings_before_request(self):
        self.settings["LESSON12_CHAT_URL"] = "https://example.invalid/chat/completions"
        with self.assertRaisesRegex(ValueError, "LESSON12_API_KEY"):
            demo.choose_with_model({})
        self.settings.clear()
        with self.assertRaisesRegex(ValueError, "LESSON12_CHAT_URL"):
            demo.choose_with_model({})
        self.http.assert_not_called()

    def test_only_visible_information_is_sent(self):
        self.http.side_effect = [response(a) for a in ("query_order", "query_logistics", "ask_time", "answer")]
        with redirect_stdout(io.StringIO()) as output:
            demo.main(["--case", "noon"])
        views = []
        for call in self.http.call_args_list:
            request = call.args[0]
            self.assertEqual(request.full_url, self.settings["LESSON12_CHAT_URL"])
            self.assertIsNone(request.get_header("Authorization"))
            payload = json.loads(request.data)
            self.assertEqual(payload["model"], "demo")
            views.append(json.loads(payload["messages"][1]["content"]))
        self.assertEqual([v["deadline"] for v in views], [None, None, None, 12])
        self.assertIsNone(views[0]["logistics_no"])
        self.assertEqual(views[1]["order"]["status_name"], "已发货")
        self.assertEqual(views[2]["logistics"]["eta"], [14, 18])
        self.assertIn("赶不上", output.getvalue())

    def test_model_cannot_bypass_workflow(self):
        self.settings["LESSON12_CHAT_URL"] = "https://example.invalid/chat/completions"
        self.settings["LESSON12_API_KEY"] = "fixture-key"
        self.http.return_value = response("submit_reminder")
        row = demo.replay("remind", chooser=demo.choose_with_model)[0]
        self.assertEqual((row["action"], row["writes"]), ("blocked", 0))
        request = self.http.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer fixture-key")
        self.assertNotIn(b"fixture-key", request.data)

    def test_bad_responses_stop_instead_of_falling_back(self):
        self.http.side_effect = [TimeoutError(), io.BytesIO(b"{}"), response("  ")]
        for _ in range(3):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                demo.main(["--case", "noon"])
            self.assertEqual(error.exception.code, 1)
        self.assertEqual(self.http.call_count, 3)


if __name__ == "__main__":
    unittest.main()
