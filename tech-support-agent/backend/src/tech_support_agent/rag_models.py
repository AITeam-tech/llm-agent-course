from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from typing import Sequence
from urllib.parse import quote

import httpx

from .config import RagConfig


class RagModelUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class RagModelStatus:
    embedding_model_id: str
    reranker_model_id: str | None
    embedding_ready: bool
    reranker_ready: bool


class LocalRagModels:
    """Local dense retrieval and cross-encoder inference with explicit downloads."""

    def __init__(self, config: RagConfig):
        self.config = config
        self._embedding_model = None
        self._reranker_model = None

    def prepare_models(self, *, include_reranker: bool = True) -> RagModelStatus:
        try:
            if self.config.embedding_provider == "apple_nl":
                self._get_apple_embedding()
                reranker_ready = True
                if (
                    include_reranker
                    and self.config.reranker_enabled
                    and self.config.reranker_provider != "embedding_similarity"
                ):
                    self._download_model_repository(self.config.reranker_model_id)
                    self._get_reranker_model()
                return RagModelStatus(
                    embedding_model_id=self.config.embedding_model_id,
                    reranker_model_id=(
                        self.config.reranker_model_id if self.config.reranker_enabled else None
                    ),
                    embedding_ready=True,
                    reranker_ready=reranker_ready,
                )

            self._download_model_repository(self.config.embedding_model_id)
            reranker_ready = False
            if include_reranker and self.config.reranker_enabled:
                self._download_model_repository(self.config.reranker_model_id)
                reranker_ready = True
            return RagModelStatus(
                embedding_model_id=self.config.embedding_model_id,
                reranker_model_id=(
                    self.config.reranker_model_id if self.config.reranker_enabled else None
                ),
                embedding_ready=True,
                reranker_ready=reranker_ready or not self.config.reranker_enabled,
            )
        except (httpx.HTTPError, OSError, ValueError) as exc:  # pragma: no cover - network error
            raise RagModelUnavailableError(f"下载本地 RAG 模型失败：{exc}") from exc

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.config.embedding_provider == "apple_nl":
            return [self._apple_vector(text) for text in texts]
        model = self._get_embedding_model()
        try:
            vectors = model.encode(
                list(texts),
                batch_size=self.config.embedding_batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        except Exception as exc:  # pragma: no cover - provider runtime error
            raise RagModelUnavailableError(f"生成文档向量失败：{exc}") from exc
        return [list(map(float, vector)) for vector in vectors]

    def embed_query(self, query: str) -> list[float]:
        vectors = self.embed_documents([query])
        return vectors[0]

    def rerank(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        if not self.config.reranker_enabled:
            return [0.0 for _ in passages]
        if self.config.reranker_provider == "embedding_similarity":
            query_vector = self.embed_query(query)
            return [self._cosine(query_vector, self._apple_vector(passage)) for passage in passages]
        model = self._get_reranker_model()
        try:
            scores = model.predict(
                [(query, passage) for passage in passages],
                batch_size=self.config.embedding_batch_size,
                show_progress_bar=False,
            )
        except Exception as exc:  # pragma: no cover - provider runtime error
            raise RagModelUnavailableError(f"重排知识片段失败：{exc}") from exc
        return [float(score) for score in scores]

    def _get_embedding_model(self):
        if self._embedding_model is not None:
            return self._embedding_model
        try:
            from sentence_transformers import SentenceTransformer

            self._embedding_model = SentenceTransformer(
                str(self._model_dir(self.config.embedding_model_id)),
                device=self._resolve_device(self.config.embedding_device),
                trust_remote_code=True,
                local_files_only=True,
            )
        except Exception as exc:
            raise RagModelUnavailableError(
                "本地 Embedding 模型不可用。请先运行离线索引命令的 --prepare-models。"
            ) from exc
        return self._embedding_model

    def _get_apple_embedding(self):
        if self._embedding_model is not None:
            return self._embedding_model
        try:
            from NaturalLanguage import NLEmbedding, NLLanguageSimplifiedChinese

            embedding = NLEmbedding.sentenceEmbeddingForLanguage_(
                NLLanguageSimplifiedChinese
            )
        except Exception as exc:  # pragma: no cover - macOS framework error
            raise RagModelUnavailableError("无法加载 macOS NaturalLanguage 中文句向量。") from exc
        if embedding is None:
            raise RagModelUnavailableError("当前 macOS 未提供中文句向量模型。")
        self._embedding_model = embedding
        return embedding

    def _apple_vector(self, text: str) -> list[float]:
        embedding = self._get_apple_embedding()
        vector = embedding.vectorForString_(text)
        if vector is None:
            raise RagModelUnavailableError("macOS 中文句向量无法编码该文本。")
        values = [float(value) for value in vector]
        if len(values) != self.config.embedding_dimensions:
            raise RagModelUnavailableError(
                f"中文句向量维度为 {len(values)}，与配置 {self.config.embedding_dimensions} 不一致。"
            )
        norm = sum(value * value for value in values) ** 0.5
        return [value / norm for value in values] if norm else values

    def _get_reranker_model(self):
        if self._reranker_model is not None:
            return self._reranker_model
        try:
            from sentence_transformers import CrossEncoder

            self._reranker_model = CrossEncoder(
                str(self._model_dir(self.config.reranker_model_id)),
                device=self._resolve_device(self.config.reranker_device),
                trust_remote_code=True,
                local_files_only=True,
            )
        except Exception as exc:
            raise RagModelUnavailableError(
                "本地重排模型不可用。请先运行离线索引命令的 --prepare-models。"
            ) from exc
        return self._reranker_model

    def _download_model_repository(self, model_id: str) -> None:
        model_dir = self._model_dir(model_id)
        model_dir.mkdir(parents=True, exist_ok=True)
        api_url = f"{self.config.embedding_model_endpoint}/api/models/{model_id}"
        with httpx.Client(
            timeout=httpx.Timeout(connect=15, read=180, write=30, pool=30),
            follow_redirects=True,
        ) as client:
            response = client.get(api_url)
            response.raise_for_status()
            siblings = response.json().get("siblings", [])
            filenames = [
                item["rfilename"]
                for item in siblings
                if isinstance(item, dict)
                and isinstance(item.get("rfilename"), str)
                and self._required_file(item["rfilename"])
            ]
            if not filenames:
                raise ValueError(f"模型仓库未返回可下载文件：{model_id}")
            # Hugging Face repositories commonly publish both formats for the
            # same weights. SentenceTransformers prefers safetensors, so do
            # not spend disk space and network time fetching the duplicate
            # PyTorch checkpoint when the safer format is available.
            if "model.safetensors" in filenames:
                filenames = [
                    filename for filename in filenames if filename != "pytorch_model.bin"
                ]
            for filename in filenames:
                target = model_dir / filename
                if target.is_file() and target.stat().st_size > 0:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_suffix(f"{target.suffix}.part")
                url = (
                    f"{self.config.embedding_model_endpoint}/{model_id}/resolve/main/"
                    f"{quote(filename, safe='/')}"
                )
                self._download_file(client, url, partial)
                partial.replace(target)

    def _download_file(self, client: httpx.Client, url: str, partial: Path) -> None:
        remote_size = self._remote_file_size(client, url)
        if (
            remote_size is None
            or self.config.embedding_download_parallelism == 1
            or (partial.stat().st_size if partial.exists() else 0) >= remote_size
        ):
            self._download_file_with_resume(client, url, partial)
            return
        self._download_file_in_segments(client, url, partial, remote_size)

    def _remote_file_size(self, client: httpx.Client, url: str) -> int | None:
        with client.stream(
            "GET",
            url,
            headers={"Range": "bytes=0-0"},
            follow_redirects=True,
        ) as response:
            response.raise_for_status()
            content_range = response.headers.get("content-range", "")
            if response.status_code == 206 and "/" in content_range:
                try:
                    return int(content_range.rsplit("/", maxsplit=1)[1])
                except ValueError:
                    return None
        return None

    def _download_file_in_segments(
        self,
        client: httpx.Client,
        url: str,
        partial: Path,
        remote_size: int,
    ) -> None:
        segment_dir = partial.with_name(f"{partial.name}.segments")
        segment_dir.mkdir(parents=True, exist_ok=True)
        while True:
            offset = partial.stat().st_size if partial.exists() else 0
            if offset >= remote_size:
                return
            self._append_ready_segments(partial, segment_dir, remote_size)
            offset = partial.stat().st_size if partial.exists() else 0
            if offset >= remote_size:
                return
            segments = self._next_segments(segment_dir, offset, remote_size)
            with ThreadPoolExecutor(
                max_workers=self.config.embedding_download_parallelism
            ) as executor:
                futures = [
                    executor.submit(
                        self._download_segment_with_retry,
                        url,
                        start,
                        end,
                        path,
                    )
                    for start, end, path in segments
                    if not self._is_complete_segment(path, start, end)
                ]
                for future in futures:
                    future.result()

    def _next_segments(
        self,
        segment_dir: Path,
        offset: int,
        remote_size: int,
    ) -> list[tuple[int, int, Path]]:
        segment_size = self.config.embedding_download_segment_bytes
        segments = []
        for index in range(self.config.embedding_download_parallelism):
            start = offset + index * segment_size
            if start >= remote_size:
                break
            end = min(start + segment_size, remote_size) - 1
            segments.append((start, end, self._segment_path(segment_dir, start, end)))
        return segments

    def _append_ready_segments(
        self,
        partial: Path,
        segment_dir: Path,
        remote_size: int,
    ) -> None:
        segment_size = self.config.embedding_download_segment_bytes
        while True:
            offset = partial.stat().st_size if partial.exists() else 0
            if offset >= remote_size:
                return
            end = min(offset + segment_size, remote_size) - 1
            segment = self._segment_path(segment_dir, offset, end)
            if not self._is_complete_segment(segment, offset, end):
                return
            with partial.open("ab") as output, segment.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
            segment.unlink()

    @staticmethod
    def _segment_path(segment_dir: Path, start: int, end: int) -> Path:
        return segment_dir / f"{start:012d}-{end:012d}.chunk"

    @staticmethod
    def _is_complete_segment(segment: Path, start: int, end: int) -> bool:
        return segment.is_file() and segment.stat().st_size == end - start + 1

    def _download_segment_with_retry(
        self,
        url: str,
        start: int,
        end: int,
        segment: Path,
    ) -> None:
        expected_size = end - start + 1
        with httpx.Client(
            timeout=httpx.Timeout(connect=15, read=180, write=30, pool=30),
            follow_redirects=True,
        ) as client:
            for attempt in range(self.config.embedding_download_max_retries + 1):
                temporary = segment.with_suffix(".download")
                try:
                    with client.stream(
                        "GET",
                        url,
                        headers={"Range": f"bytes={start}-{end}"},
                    ) as response:
                        response.raise_for_status()
                        if response.status_code != 206:
                            raise OSError("模型镜像未按 Range 返回分段数据。")
                        with temporary.open("wb") as output:
                            for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                                output.write(chunk)
                    if temporary.stat().st_size != expected_size:
                        raise OSError("模型镜像返回的分段大小不完整。")
                    temporary.replace(segment)
                    return
                except (httpx.HTTPError, OSError):
                    temporary.unlink(missing_ok=True)
                    if attempt >= self.config.embedding_download_max_retries:
                        raise
                    sleep(self.config.embedding_download_retry_delay_seconds)

    def _download_file_with_resume(
        self,
        client: httpx.Client,
        url: str,
        partial: Path,
    ) -> None:
        for attempt in range(self.config.embedding_download_max_retries + 1):
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {"Range": f"bytes={offset}-"} if offset else {}
            try:
                with client.stream("GET", url, headers=headers, follow_redirects=True) as download:
                    download.raise_for_status()
                    append = offset > 0 and download.status_code == 206
                    with partial.open("ab" if append else "wb") as stream:
                        for chunk in download.iter_bytes(chunk_size=1024 * 1024):
                            stream.write(chunk)
                return
            except (httpx.HTTPError, OSError):
                if attempt >= self.config.embedding_download_max_retries:
                    raise
                sleep(self.config.embedding_download_retry_delay_seconds)

    def _model_dir(self, model_id: str) -> Path:
        return self.config.embedding_cache_dir / model_id.replace("/", "--")

    @staticmethod
    def _required_file(filename: str) -> bool:
        excluded_prefixes = ("imgs/", "onnx/")
        excluded_names = {
            ".gitattributes",
            "README.md",
            "long.jpg",
            "colbert_linear.pt",
            "sparse_linear.pt",
        }
        return not filename.startswith(excluded_prefixes) and filename not in excluded_names

    @staticmethod
    def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
        return sum(a * b for a, b in zip(left, right, strict=True))

    @staticmethod
    def _resolve_device(configured_device: str) -> str:
        if configured_device != "auto":
            return configured_device
        try:
            import torch
        except ImportError:
            return "cpu"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
        if torch.cuda.is_available():
            return "cuda"
        return "cpu"
