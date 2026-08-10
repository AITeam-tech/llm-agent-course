"""Regression tests for retrieval evaluation metrics and CLI behavior."""

from __future__ import annotations

import json
import sys

import pytest

from ch04_rag import evaluate
from ch04_rag.evaluate import (
    EvalQuery,
    EvalResult,
    _compute_recall,
    _evaluate_queries,
    _print_results,
    load_query_set,
)
from ch04_rag.models import ChunkFragment, SearchHit
from ch04_rag.retrieval import RetrievalUnavailableError


def _hit(
    content: str = "预售商品支付尾款后 7 天内完成发货，以公示日期为准。",
    source_uri: str = "ch04/knowledge/presale-shipping.md",
) -> SearchHit:
    return SearchHit(
        chunk_id="presale:1",
        title="预售商品发货规则",
        content=content,
        source_uri=source_uri,
        source_version="sha256:test",
        product_type="presale",
        score=1.0,
        rrf_score=0.5,
        rerank_score=1.0,
        retrieval_mode="hybrid_server_rrf",
        fragments=[
            ChunkFragment(
                section_path="预售商品发货规则 > 发货时间",
                content_span=(0, len(content)),
                source_span=(0, len(content)),
            )
        ],
    )


class StubRetriever:
    def __init__(self, hits: list[SearchHit]):
        self.hits = hits
        self.calls: list[tuple[str, str | None, int | None]] = []

    def search(self, query: str, *, product_type: str | None, limit: int | None = None):
        self.calls.append((query, product_type, limit))
        return self.hits[:limit], "hybrid_server_rrf", None


class UnavailableRetriever:
    def search(self, query: str, *, product_type: str | None, limit: int | None = None):
        raise RetrievalUnavailableError("test Elasticsearch outage")


def test_load_query_set_populates_expected_conditions(tmp_path):
    query_set = tmp_path / "query_set.json"
    query_set.write_text(
        json.dumps(
            [
                {
                    "query_id": "presale-01",
                    "query": "预售商品什么时候发货",
                    "product_type": "presale",
                    "expected_source_uri": "ch04/knowledge/presale-shipping.md",
                    "gold_sections": ["预售商品发货规则 > 发货时间"],
                    "gold_chunk_ids": ["presale:1"],
                    "expected_conditions": ["支付尾款", "7 天内"],
                    "must_reject": False,
                }
            ]
        ),
        encoding="utf-8",
    )

    queries = load_query_set(query_set)

    assert queries[0].expected_conditions == ["支付尾款", "7 天内"]
    assert queries[0].expected_sections == ["预售商品发货规则 > 发货时间"]
    assert queries[0].expected_chunk_ids == ["presale:1"]


def test_print_results_handles_expected_conditions(capsys):
    result = EvalResult(
        query_id="presale-01",
        query="预售商品什么时候发货",
        expected_source_uri="ch04/knowledge/presale-shipping.md",
        must_reject=False,
        status="pass",
        detail="ok",
        top_k=2,
        result_count=1,
        latency_ms=2.5,
        hit_source_uris=["ch04/knowledge/presale-shipping.md"],
        first_content="支付尾款后 7 天内完成发货",
        expected_conditions=["支付尾款", "7 天内"],
    )

    _print_results([result], [], 2)

    assert "First-hit applicability:    100.00%" in capsys.readouterr().out


def test_condition_completeness_uses_all_and_marks_result_failed():
    query = EvalQuery(
        query_id="presale-01",
        query="预售商品什么时候发货",
        product_type="presale",
        expected_source_uri="ch04/knowledge/presale-shipping.md",
        expected_conditions=["公示日期", "支付尾款"],
        must_reject=False,
    )
    retriever = StubRetriever([_hit("预售商品以公示日期为准。")])

    result = _evaluate_queries(retriever, [query], top_k=2)[0]

    assert result.status == "fail"
    assert "支付尾款" in result.detail
    assert _compute_recall([result], 2)[1] == 0.0


def test_condition_completeness_accepts_complementary_chunks_in_one_document():
    query = EvalQuery(
        query_id="presale-01",
        query="预售商品什么时候发货",
        product_type="presale",
        expected_source_uri="ch04/knowledge/presale-shipping.md",
        expected_conditions=["公示日期", "支付尾款"],
        must_reject=False,
    )
    complementary = [
        _hit("预售商品以公示日期为准。"),
        _hit("用户支付尾款成功后 7 天内完成发货。"),
    ]

    result = _evaluate_queries(StubRetriever(complementary), [query], top_k=2)[0]

    assert result.status == "pass"
    assert "公示日期" in result.evidence_content
    assert "支付尾款" in result.evidence_content


def test_evaluation_passes_top_k_to_retriever_and_validates_it():
    query = EvalQuery(
        query_id="presale-01",
        query="预售商品什么时候发货",
        product_type="presale",
        expected_source_uri="ch04/knowledge/presale-shipping.md",
        expected_conditions=[],
        must_reject=False,
    )
    retriever = StubRetriever([_hit()])

    _evaluate_queries(retriever, [query], top_k=3)

    assert retriever.calls == [("预售商品什么时候发货", "presale", 3)]
    with pytest.raises(ValueError, match="top_k"):
        _evaluate_queries(retriever, [query], top_k=0)


def test_must_reject_is_explicitly_not_evaluated_by_retrieval_script():
    query = EvalQuery(
        query_id="should-reject",
        query="预售商品支付尾款后几天发货",
        product_type="presale",
        expected_source_uri=None,
        expected_conditions=[],
        must_reject=True,
    )

    result = _evaluate_queries(StubRetriever([_hit()]), [query], top_k=1)[0]

    assert result.status == "not_evaluated"
    assert "retrieval-only" in result.detail


def test_unavailable_must_reject_is_not_counted_as_pass():
    query = EvalQuery(
        query_id="irrelevant-01",
        query="退款规则是什么",
        product_type=None,
        expected_source_uri=None,
        expected_conditions=[],
        must_reject=True,
    )

    result = _evaluate_queries(UnavailableRetriever(), [query], top_k=1)[0]

    assert result.status == "unavailable"
    assert _compute_recall([result], 1) == (0.0, 0.0)


def test_main_runs_full_cli_evaluation(tmp_path, settings, monkeypatch, capsys):
    query_set = tmp_path / "query_set.json"
    query_set.write_text(
        json.dumps(
            [
                {
                    "query_id": "presale-01",
                    "query": "预售商品什么时候发货",
                    "product_type": "presale",
                    "expected_source_uri": "ch04/knowledge/presale-shipping.md",
                    "expected_conditions": [],
                    "must_reject": False,
                }
            ]
        ),
        encoding="utf-8",
    )
    retriever = StubRetriever([_hit()])
    monkeypatch.setattr(evaluate.Settings, "from_env", lambda: settings)
    monkeypatch.setattr(evaluate, "_make_retriever", lambda _: retriever)
    monkeypatch.setattr(
        sys,
        "argv",
        ["evaluate", "--query-set", str(query_set), "--top-k", "1"],
    )

    evaluate.main()

    assert "Evaluation Results (top_k=1)" in capsys.readouterr().out
