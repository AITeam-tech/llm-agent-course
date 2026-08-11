from __future__ import annotations

from dataclasses import replace
import json

import httpx

from ch04_rag.embeddings import BailianModels


def _bailian_settings(settings):
    return replace(
        settings,
        llm_base_url=(
            "https://workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
        ),
    )


def test_bailian_embedding_uses_compatible_endpoint_and_preserves_input_order(settings):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = json.loads(request.content)
        assert request.url.path == "/compatible-mode/v1/embeddings"
        assert request.headers["authorization"] == "Bearer test-key"
        assert payload == {
            "model": "qwen3.7-text-embedding",
            "input": ["first", "second"],
            "dimensions": 1024,
            "encoding_format": "float",
        }
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [2.0] * 1024},
                    {"index": 0, "embedding": [1.0] * 1024},
                ]
            },
        )

    models = BailianModels(
        _bailian_settings(settings), transport=httpx.MockTransport(handler)
    )

    assert models.embed_documents(["first", "second"]) == [[1.0] * 1024, [2.0] * 1024]
    assert len(requests) == 1


def test_bailian_embedding_batches_at_twenty_inputs(settings):
    batch_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        inputs = payload["input"]
        batch_sizes.append(len(inputs))
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [float(index)] * 1024}
                    for index in range(len(inputs))
                ]
            },
        )

    models = BailianModels(
        _bailian_settings(settings), transport=httpx.MockTransport(handler)
    )
    vectors = models.embed_documents([f"document-{index}" for index in range(21)])

    assert batch_sizes == [20, 1]
    assert len(vectors) == 21
    assert vectors[20] == [0.0] * 1024


def test_bailian_reranker_uses_compatible_api_and_restores_candidate_order(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.url.path == "/compatible-api/v1/reranks"
        assert request.headers["authorization"] == "Bearer test-key"
        assert payload == {
            "model": "qwen3-rerank",
            "query": "预售商品什么时候发货？",
            "documents": ["预售规则", "现货规则"],
            "top_n": 2,
            "instruct": (
                "Given a search query, retrieve relevant passages that answer the query."
            ),
        }
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.2},
                    {"index": 0, "relevance_score": 0.9},
                ]
            },
        )

    models = BailianModels(
        _bailian_settings(settings), transport=httpx.MockTransport(handler)
    )

    assert models.rerank("预售商品什么时候发货？", ["预售规则", "现货规则"]) == [0.9, 0.2]
