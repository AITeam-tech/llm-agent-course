from __future__ import annotations

import platform
import os
from pathlib import Path
from typing import Protocol, Sequence
from urllib.parse import quote

import httpx

from .config import Settings


class ModelUnavailableError(RuntimeError):
    pass


class EmbeddingModel(Protocol):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    def rerank(self, query: str, passages: Sequence[str]) -> list[float]: ...


def resolve_device(configured_device: str) -> str:
    if configured_device != "auto":
        return configured_device
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if platform.system() == "Darwin" and torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


class SentenceTransformerModels:
    """Lazy BGE loader that works on CUDA, Apple MPS, and CPU."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._embedding_model = None
        self._reranker_model = None

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_embedding_model()
        try:
            values = model.encode(
                list(texts),
                batch_size=8,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise ModelUnavailableError(f"Embedding failed: {exc}") from exc
        return [list(map(float, vector)) for vector in values]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def rerank(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        model = self._get_reranker_model()
        try:
            scores = model.predict(
                [(query, passage) for passage in passages],
                batch_size=8,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise ModelUnavailableError(f"Reranking failed: {exc}") from exc
        return [float(score) for score in scores]

    def _get_embedding_model(self):
        if self._embedding_model is None:
            try:
                from sentence_transformers import SentenceTransformer

                model_dir = self._prepare_repository(self.settings.embedding_model_id)
                self._embedding_model = SentenceTransformer(
                    str(model_dir),
                    device=resolve_device(self.settings.device),
                    trust_remote_code=True,
                )
            except Exception as exc:
                raise ModelUnavailableError(
                    "BGE-M3 is unavailable. Check the network, model cache, and device."
                ) from exc
        return self._embedding_model

    def _get_reranker_model(self):
        if self._reranker_model is None:
            try:
                from sentence_transformers import CrossEncoder

                model_dir = self._prepare_repository(self.settings.reranker_model_id)
                self._reranker_model = CrossEncoder(
                    str(model_dir),
                    device=resolve_device(self.settings.device),
                    trust_remote_code=True,
                )
            except Exception as exc:
                raise ModelUnavailableError(
                    "BGE Reranker Base is unavailable. Hybrid retrieval can continue without it."
                ) from exc
        return self._reranker_model

    def _prepare_repository(self, model_id: str) -> Path:
        model_dir = self.settings.model_cache_dir / model_id.replace("/", "--")
        model_dir.mkdir(parents=True, exist_ok=True)
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(connect=20, read=600, write=60, pool=60)) as client:
            response = client.get(f"{self.settings.hf_endpoint.rstrip('/')}/api/models/{model_id}")
            response.raise_for_status()
            siblings = response.json().get("siblings", [])
            filenames = [
                item["rfilename"]
                for item in siblings
                if isinstance(item, dict)
                and isinstance(item.get("rfilename"), str)
                and self._is_required_model_file(item["rfilename"])
            ]
            if not filenames:
                raise ModelUnavailableError(f"No model files were listed for {model_id}")
            for filename in filenames:
                target = model_dir / filename
                if target.is_file() and target.stat().st_size > 0:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_suffix(f"{target.suffix}.part")
                url = f"{self.settings.hf_endpoint.rstrip('/')}/{model_id}/resolve/main/{quote(filename, safe='/')}"
                with client.stream("GET", url) as download:
                    download.raise_for_status()
                    with partial.open("wb") as handle:
                        for block in download.iter_bytes(chunk_size=1024 * 1024):
                            handle.write(block)
                partial.replace(target)
        return model_dir

    @staticmethod
    def _is_required_model_file(filename: str) -> bool:
        if filename.startswith(("imgs/", "onnx/")):
            return False
        return filename.endswith((".json", ".bin", ".pt", ".model"))
