from __future__ import annotations

from .config import Settings
from .memory import MemoryService


def main() -> None:
    settings = Settings.from_yaml()
    if not settings.memory.enabled:
        raise SystemExit(
            "Set MEMORY_ENABLED=true and configure the Tablestore AccessKey first."
        )
    MemoryService(settings).create_memory_store()
    print(f"Created memory store: {settings.memory.memory_store_name}")
