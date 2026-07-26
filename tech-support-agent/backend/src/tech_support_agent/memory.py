from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Callable

from .config import MemoryConfig, Settings


logger = logging.getLogger(__name__)


class MemoryServiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class MemoryScope:
    app_id: str
    tenant_id: str
    agent_id: str
    run_id: str

    def as_payload(self) -> dict[str, str]:
        return {
            "appId": self.app_id,
            "tenantId": self.tenant_id,
            "agentId": self.agent_id,
            "runId": self.run_id,
        }


@dataclass(frozen=True)
class MemorySearchResult:
    memories: list[dict[str, Any]]
    error: str | None = None


class MemoryService:
    """Thin, non-fatal adapter around the Tablestore native memory API."""

    def __init__(
        self,
        settings: Settings,
        *,
        client_factory: Callable[..., Any] | None = None,
    ):
        self.config: MemoryConfig = settings.memory
        self._client_factory = client_factory
        self._client: Any | None = None

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def create_memory_store(self) -> None:
        client = self._require_client()
        client.create_memory_store(
            {"memoryStoreName": self.config.memory_store_name}
        )

    def search(self, query: str) -> MemorySearchResult:
        if not self.enabled or not query.strip():
            return MemorySearchResult(memories=[])
        try:
            payload = {
                "memoryStoreName": self.config.memory_store_name,
                "scope": self._search_scope().as_payload(),
                "query": query,
                "topK": self.config.top_k,
                "enableRerank": self.config.enable_rerank,
            }
            response = self._require_client().search_memories(payload) or {}
            return MemorySearchResult(memories=self._normalize_results(response))
        except Exception as exc:
            logger.warning("Long-term memory search failed: %s", type(exc).__name__)
            return MemorySearchResult(memories=[], error=type(exc).__name__)

    def write_turn(
        self,
        *,
        thread_id: str,
        user_query: str,
        assistant_answer: str,
        trace_id: str,
    ) -> str | None:
        if not self.enabled:
            return None
        try:
            payload = {
                "memoryStoreName": self.config.memory_store_name,
                "scope": self._write_scope(thread_id).as_payload(),
                "messages": [
                    {"role": "user", "content": user_query},
                    {"role": "assistant", "content": assistant_answer},
                ],
                "metadata": {
                    "source": "chat",
                    "channel": "web",
                    "trace_id": trace_id,
                },
                "sync": False,
            }
            self._require_client().add_memories(payload)
            return None
        except Exception as exc:
            logger.warning("Long-term memory write failed: %s", type(exc).__name__)
            return type(exc).__name__

    def _search_scope(self) -> MemoryScope:
        return MemoryScope(
            app_id=self.config.app_id,
            tenant_id=self.config.tenant_id,
            agent_id=self.config.agent_id,
            run_id="*",
        )

    def _write_scope(self, thread_id: str) -> MemoryScope:
        return MemoryScope(
            app_id=self.config.app_id,
            tenant_id=self.config.tenant_id,
            agent_id=self.config.agent_id,
            run_id=thread_id,
        )

    def _require_client(self) -> Any:
        if not self.enabled:
            raise MemoryServiceError("Long-term memory is disabled.")
        if self._client is not None:
            return self._client
        factory = self._client_factory
        if factory is None:
            try:
                from tablestore import OTSClient
            except ImportError as exc:  # pragma: no cover - dependency guard
                raise MemoryServiceError(
                    "tablestore is not installed."
                ) from exc
            factory = OTSClient
        self._client = factory(
            self.config.ots_endpoint,
            self.config.access_key_id,
            self.config.access_key_secret,
            self.config.ots_instance_name,
            socket_timeout=self.config.request_timeout_seconds,
        )
        return self._client

    def _normalize_results(self, response: dict[str, Any]) -> list[dict[str, Any]]:
        results = response.get("results") or []
        normalized: list[dict[str, Any]] = []
        remaining = self.config.max_context_chars
        for item in results:
            if not isinstance(item, dict):
                continue
            unit = item.get("unit") if isinstance(item.get("unit"), dict) else item
            text = str(unit.get("text") or unit.get("memory") or "").strip()
            if not text or remaining <= 0:
                continue
            text = text[:remaining]
            remaining -= len(text)
            normalized.append(
                {
                    "text": text,
                    "score": item.get("score"),
                }
            )
        return normalized
