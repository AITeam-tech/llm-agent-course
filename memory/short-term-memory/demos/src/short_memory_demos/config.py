from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo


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


@dataclass(frozen=True)
class PostgresSettings:
    connection_string: str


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
    )


def load_postgres_settings() -> PostgresSettings:
    database = os.getenv("POSTGRES_DB")
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    missing = [
        name
        for name, value in (
            ("POSTGRES_DB", database),
            ("POSTGRES_USER", user),
            ("POSTGRES_PASSWORD", password),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            f"未配置 {', '.join(missing)}，请先在 demos/.env 或进程环境中设置。"
        )

    # 使用 psycopg 生成连接串，密码中的 +、= 等字符无需手工 URL 编码。
    return PostgresSettings(
        connection_string=make_conninfo(
            host=os.getenv(
                "POSTGRES_HOST", "llm-agent-course.rwlb.rds.aliyuncs.com"
            ),
            port=os.getenv("POSTGRES_PORT", "5432"),
            dbname=database,
            user=user,
            password=password,
            sslmode=os.getenv("POSTGRES_SSLMODE", "prefer"),
        )
    )


settings = load_settings()
