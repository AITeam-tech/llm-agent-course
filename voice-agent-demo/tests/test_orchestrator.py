import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from voice_agent_demo.orchestrator import VoiceOrchestrator


class FakeLlm:
    def stream_reply(self, user_text, history):
        self.last_call = (user_text, list(history))
        yield "订单"
        yield "已经发货。"
        yield "预计明天送达。"


class FakeTts:
    def __init__(self):
        self.sentences = []

    def speak(self, text):
        self.sentences.append(text)


class OrchestratorTest(unittest.TestCase):
    def test_final_asr_is_sent_to_llm_and_sentences_to_tts(self):
        llm = FakeLlm()
        tts = FakeTts()
        orchestrator = VoiceOrchestrator(llm, tts)
        orchestrator.submit_asr_final("查询订单")

        orchestrator._turns.join()
        orchestrator.stop()

        self.assertEqual(llm.last_call[0], "查询订单")
        self.assertEqual(tts.sentences, ["订单已经发货。", "预计明天送达。"])
        self.assertEqual(
            orchestrator.history,
            [
                {"role": "user", "content": "查询订单"},
                {"role": "assistant", "content": "订单已经发货。预计明天送达。"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
