from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # Fill the local API key here. Never commit a real key to the repository.
    qwen_api_key: str = ""
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_model: str = "qwen-plus"
    mysql_url: str = (
        "mysql+pymysql://short_memory:short_memory@127.0.0.1:3306/short_memory"
    )
    app_host: str = "127.0.0.1"
    app_port: int = 8000


settings = Settings()
