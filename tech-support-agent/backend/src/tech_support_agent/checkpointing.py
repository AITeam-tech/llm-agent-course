from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
import warnings

warnings.filterwarnings(
    "ignore",
    message=r"The default value of `allowed_objects` will change in a future version",
)
from langgraph.checkpoint.sqlite import SqliteSaver


class CheckpointStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._manager: AbstractContextManager[SqliteSaver] = SqliteSaver.from_conn_string(
            str(self.path)
        )
        self.saver = self._manager.__enter__()
        self.saver.setup()

    def close(self) -> None:
        self._manager.__exit__(None, None, None)

    def summarize(self, config: dict[str, Any], graph: Any) -> dict[str, Any]:
        try:
            snapshot = graph.get_state(config)
        except Exception:
            return {
                "checkpoint_available": False,
                "checkpoint_id": None,
                "checkpoint_ns": None,
                "checkpoint_history_count": 0,
                "checkpoint_value_keys": [],
            }
        if snapshot is None:
            return {
                "checkpoint_available": False,
                "checkpoint_id": None,
                "checkpoint_ns": None,
                "checkpoint_history_count": 0,
                "checkpoint_value_keys": [],
            }
        configurable = getattr(snapshot, "config", {}).get("configurable", {})
        history_count = sum(1 for _ in graph.get_state_history(config, limit=20))
        values = getattr(snapshot, "values", {}) or {}
        return {
            "checkpoint_available": True,
            "checkpoint_id": configurable.get("checkpoint_id"),
            "checkpoint_ns": configurable.get("checkpoint_ns"),
            "checkpoint_history_count": history_count,
            "checkpoint_value_keys": sorted(values.keys()) if isinstance(values, dict) else [],
        }
