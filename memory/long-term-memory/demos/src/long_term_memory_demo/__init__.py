"""电商客服长期记忆 Demo。"""

import os

# 包入口先于子模块执行，确保 Mem0 不创建 telemetry 或迁移索引。
os.environ["MEM0_TELEMETRY"] = "false"
