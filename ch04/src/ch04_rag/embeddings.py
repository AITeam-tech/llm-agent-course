from __future__ import annotations

from typing import Any, Protocol, Sequence

import httpx

from .config import ConfigurationError, Settings


class ModelUnavailableError(RuntimeError):
    pass


class EmbeddingModel(Protocol):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    def rerank(self, query: str, passages: Sequence[str]) -> list[float]: ...


class BailianModels:
    """Alibaba Cloud Bailian embedding and reranking API client."""

    _EMBEDDING_BATCH_SIZE = 20
    _RERANK_LIMIT = 500

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        values: list[list[float]] = []
        for start in range(0, len(texts), self._EMBEDDING_BATCH_SIZE):
            values.extend(self._embed_batch(texts[start : start + self._EMBEDDING_BATCH_SIZE]))
        return values

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def rerank(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        if len(passages) > self._RERANK_LIMIT:
            raise ModelUnavailableError(
                f"Bailian {self.settings.reranker_model_id} accepts at most "
                f"{self._RERANK_LIMIT} passages per request"
            )
        payload = {
            "model": self.settings.reranker_model_id,
            "query": query,
            "documents": list(passages),
            "top_n": len(passages),
            "instruct": "Given a search query, retrieve relevant passages that answer the query.",
        }
        response = self._post(self._rerank_url(), payload, operation="Reranking")
        raw_results = response.get("results")
        if not isinstance(raw_results, list):
            output = response.get("output")
            raw_results = output.get("results") if isinstance(output, dict) else None
        if not isinstance(raw_results, list):
            raise ModelUnavailableError("Bailian reranker response is missing results")

        scores: list[float | None] = [None] * len(passages)
        try:
            for item in raw_results:
                index = int(item["index"])
                scores[index] = float(item["relevance_score"])
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ModelUnavailableError("Bailian reranker response has invalid results") from exc
        if any(score is None for score in scores):
            raise ModelUnavailableError("Bailian reranker did not return every passage score")
        return [float(score) for score in scores]

    def _embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        response = self._post(
            self._embedding_url(),
            {
                "model": self.settings.embedding_model_id,
                "input": list(texts),
                "dimensions": self.settings.embedding_dimensions,
                "encoding_format": "float",
            },
            operation="Embedding",
        )
        entries = response.get("data")
        if not isinstance(entries, list):
            raise ModelUnavailableError("Bailian embedding response is missing data")
        vectors: list[list[float] | None] = [None] * len(texts)
        try:
            for item in entries:
                index = int(item["index"])
                vector = [float(value) for value in item["embedding"]]
                if len(vector) != self.settings.embedding_dimensions:
                    raise ModelUnavailableError(
                        "Bailian embedding dimension does not match "
                        f"EMBEDDING_DIMENSIONS={self.settings.embedding_dimensions}"
                    )
                vectors[index] = vector
        except ModelUnavailableError:
            raise
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ModelUnavailableError("Bailian embedding response has invalid data") from exc
        if any(vector is None for vector in vectors):
            raise ModelUnavailableError("Bailian embedding did not return every input vector")
        return [list(vector) for vector in vectors if vector is not None]

    def _embedding_url(self) -> str:
        return f"{self._compatible_mode_url()}/embeddings"

    def _rerank_url(self) -> str:
        return (
            f"{self._compatible_mode_url().replace('/compatible-mode/v1', '/compatible-api/v1')}"
            "/reranks"
        )

    def _compatible_mode_url(self) -> str:
        try:
            self.settings.require_bailian_models()
        except ConfigurationError as exc:
            raise ModelUnavailableError(str(exc)) from exc
        return (self.settings.llm_base_url or "").rstrip("/")

    def _post(self, url: str, payload: dict[str, Any], *, operation: str) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=60, transport=self.transport) as client:
                response = client.post(
                    url,
                    headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            message = _response_message(exc.response)
            raise ModelUnavailableError(
                f"Bailian {operation.lower()} request failed with HTTP "
                f"{exc.response.status_code}: {message}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelUnavailableError(f"Bailian {operation.lower()} request failed: {exc}") from exc
        if not isinstance(data, dict):
            raise ModelUnavailableError(f"Bailian {operation.lower()} response is not an object")
        return data


def _response_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.reason_phrase
    if isinstance(body, dict):
        return str(body.get("message") or body.get("code") or response.reason_phrase)
    return response.reason_phrase
