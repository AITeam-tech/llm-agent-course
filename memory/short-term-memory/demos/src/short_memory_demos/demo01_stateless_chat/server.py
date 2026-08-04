import uvicorn

from .app import app


if __name__ == "__main__":
    # Demo 01 固定使用 8001，与其他 Demo 同时启动时不会抢占端口。
    uvicorn.run(app, host="127.0.0.1", port=8001)
