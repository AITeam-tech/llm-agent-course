from __future__ import annotations

import runpy
from pathlib import Path

import pytest
import uvicorn


DEMO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("server_path", "port"),
    [
        ("src/short_memory_demos/demo01_stateless_chat/server.py", 8001),
        ("src/short_memory_demos/demo02_in_memory_checkpoint/server.py", 8002),
        ("src/short_memory_demos/demo03_postgres_checkpoint/server.py", 8003),
        ("src/short_memory_demos/demo04_context_compression/server.py", 8004),
    ],
)
def test_server_can_run_as_a_file(monkeypatch, server_path, port):
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.append(kwargs))

    runpy.run_path(str(DEMO_ROOT / server_path), run_name="__main__")

    assert calls == [{"host": "127.0.0.1", "port": port}]
