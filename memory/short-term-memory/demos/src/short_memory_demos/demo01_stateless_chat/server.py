import sys
from pathlib import Path

import uvicorn

if __package__:
    from .app import app
else:
    # IDE 直接运行文件时没有包上下文，补入 src 后改用绝对导入。
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from short_memory_demos.demo01_stateless_chat.app import app


if __name__ == "__main__":
    # Demo 01 固定使用 8001，与其他 Demo 同时启动时不会抢占端口。
    uvicorn.run(app, host="127.0.0.1", port=8001)
