import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from voice_agent_demo.robots import ECOMMERCE_VOICE_ROBOT, robot_to_dict


class RobotProfileTest(unittest.TestCase):
    def test_ecommerce_robot_is_ready_for_voice_and_text(self):
        payload = robot_to_dict(ECOMMERCE_VOICE_ROBOT)
        self.assertEqual(payload["name"], "电商智能语音客服机器人")
        self.assertIn("语音与文本", payload["capabilities"])
        self.assertIn("不要编造订单状态", ECOMMERCE_VOICE_ROBOT.system_prompt)


if __name__ == "__main__":
    unittest.main()
