import uvicorn

from .app import app


if __name__ == "__main__":
    # Demo 02 固定使用 8002，便于和 Demo 01 并行对照测试。
    uvicorn.run(app, host="127.0.0.1", port=8002)
