from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


QWEN_BASE_URL = (
    "https://ws-69iajqoongkqv8yd.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
)


# 本机配置统一从 demos/.env 或进程环境读取，真实凭据不进入源码。
load_dotenv()


@dataclass(frozen=True)
class Settings:
    qwen_api_key: str
    qwen_base_url: str
    qwen_model: str
    mysql_url: str
    app_host: str
    app_port: int


def load_settings() -> Settings:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "未配置 DASHSCOPE_API_KEY，请先在 demos/.env 或进程环境中设置。"
        )

    return Settings(
        qwen_api_key=api_key,
        qwen_base_url=os.getenv("QWEN_BASE_URL", QWEN_BASE_URL),
        qwen_model=os.getenv("QWEN_MODEL", "qwen-plus"),
        mysql_url=os.getenv(
            "MYSQL_URL",
            "mysql+pymysql://short_memory:short_memory@127.0.0.1:3306/short_memory",
        ),
        app_host=os.getenv("APP_HOST", "127.0.0.1"),
        app_port=int(os.getenv("APP_PORT", "8000")),
    )


settings = load_settings()
