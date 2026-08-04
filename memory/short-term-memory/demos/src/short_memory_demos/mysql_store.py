from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import pymysql
from pymysql.cursors import DictCursor

from .core import Message, SessionData


class DatabaseUnavailable(RuntimeError):
    pass


class MySQLStore:
    """Demo 3 的消息存储；不保存额外的会话或业务状态。"""

    def __init__(self, url: str) -> None:
        self.url = url

    def _connect(self):
        parsed = urlparse(self.url)
        try:
            return pymysql.connect(
                host=parsed.hostname or "127.0.0.1",
                port=parsed.port or 3306,
                user=parsed.username,
                password=parsed.password or "",
                database=(parsed.path or "/").lstrip("/") or None,
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=True,
            )
        except pymysql.MySQLError as exc:
            raise DatabaseUnavailable(
                "MySQL is unavailable. Start the demo database and check mysql_url."
            ) from exc

    def initialize(self) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    user_id VARCHAR(100) NOT NULL,
                    session_id VARCHAR(150) NOT NULL,
                    messages_json JSON NOT NULL,
                    updated_at DATETIME(6) NOT NULL,
                    PRIMARY KEY (user_id, session_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )

    def load_session(self, user_id: str, session_id: str) -> SessionData:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT messages_json FROM conversations
                WHERE user_id=%s AND session_id=%s
                """,
                (user_id, session_id),
            )
            row = cur.fetchone()
        messages = self._json_load(row["messages_json"]) if row else []
        return SessionData(messages=messages)

    def append(self, user_id: str, session_id: str, message: Message) -> None:
        messages = self.load_session(user_id, session_id).messages
        messages.append(message)
        self.replace(user_id, session_id, messages)

    def replace(self, user_id: str, session_id: str, messages: list[Message]) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO conversations
                    (user_id, session_id, messages_json, updated_at)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    messages_json = VALUES(messages_json),
                    updated_at = VALUES(updated_at)
                """,
                (
                    user_id,
                    session_id,
                    json.dumps(messages, ensure_ascii=False),
                    now,
                ),
            )

    def clear(self, user_id: str, session_id: str) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM conversations WHERE user_id=%s AND session_id=%s",
                (user_id, session_id),
            )

    @staticmethod
    def _json_load(value: Any) -> list[Message]:
        if isinstance(value, list):
            return value
        return json.loads(value)
