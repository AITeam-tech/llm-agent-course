import sys
from pathlib import Path

import uvicorn

if __package__:
    from .app import app
else:
    # IDE 直接运行文件时没有包上下文，补入 src 后改用绝对导入。
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from short_memory_demos.demo02_in_memory_checkpoint.app import app


if __name__ == "__main__":
    # Demo 02 固定使用 8002，便于和 Demo 01 并行对照测试。
    uvicorn.run(app, host="127.0.0.1", port=8002)
