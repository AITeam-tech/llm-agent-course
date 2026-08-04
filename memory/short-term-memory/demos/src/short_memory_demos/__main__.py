import uvicorn

from .config import settings


if __name__ == "__main__":
    # 通过模块路径启动，保证 uvicorn 能正确加载 src 布局下的应用。
    uvicorn.run(
        "short_memory_demos.app:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=False,
    )
