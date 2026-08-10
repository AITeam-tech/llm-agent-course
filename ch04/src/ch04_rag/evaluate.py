"""RAG retrieval evaluation: source recall, metadata coverage, and applicability.

Usage:
    uv run python -m ch04_rag.evaluate --query-set evaluation/query_set.json --top-k 4
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings
from .retrieval import HybridRetriever, RetrievalUnavailableError


@dataclass
class EvalQuery:
    query_id: str
    query: str
    product_type: str | None
    expected_source_uri: str | None
    expected_conditions: list[str]
    must_reject: bool
    expected_sections: list[str] = field(default_factory=list)
    expected_chunk_ids: list[str] = field(default_factory=list)


@dataclass
class EvalResult:
    query_id: str
    query: str
    expected_source_uri: str | None
    must_reject: bool
    status: str  # "pass" | "fail" | "unavailable" | "not_evaluated"
    detail: str
    top_k: int
    result_count: int
    latency_ms: float
    hit_source_uris: list[str] = field(default_factory=list)
    first_content: str = ""
    evidence_content: str = ""
    expected_conditions: list[str] = field(default_factory=list)
    expected_sections: list[str] = field(default_factory=list)
    expected_chunk_ids: list[str] = field(default_factory=list)
    hit_section_paths: list[str] = field(default_factory=list)
    hit_chunk_ids: list[str] = field(default_factory=list)


def load_query_set(path: Path) -> list[EvalQuery]:
    """Load evaluation query set from a JSON file."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    queries: list[EvalQuery] = []
    for item in raw:
        queries.append(
            EvalQuery(
                query_id=str(item["query_id"]),
                query=str(item["query"]),
                product_type=item.get("product_type"),
                expected_source_uri=item.get("expected_source_uri"),
                expected_conditions=item.get("expected_conditions", []),
                must_reject=bool(item.get("must_reject", False)),
                expected_sections=item.get("gold_sections", []),
                expected_chunk_ids=item.get("gold_chunk_ids", []),
            )
        )
    return queries


def _compute_recall(
    results: list[EvalResult], top_k: int
) -> tuple[float, float]:
    """Compute Recall@K and first-hit applicability for retrieval queries.

    Returns:
        (recall_at_k, first_hit_applicability)
    """
    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    available = [r for r in results if r.status in {"pass", "fail"}]
    non_reject = [r for r in available if not r.must_reject]

    # Recall@K: non-reject queries where expected_source_uri appears in results
    recall_hits = sum(
        1
        for r in non_reject
        if r.expected_source_uri and r.expected_source_uri in r.hit_source_uris
    )
    recall_at_k = recall_hits / len(non_reject) if non_reject else 0.0

    # First-hit applicability: first result's content contains expected conditions
    applicable_hits = 0
    for r in non_reject:
        if not r.expected_conditions:
            # No expected conditions → applicability is trivially satisfied
            applicable_hits += 1
        elif r.first_content and all(
            cond in r.first_content for cond in r.expected_conditions
        ):
            applicable_hits += 1
    first_hit_applicability = applicable_hits / len(non_reject) if non_reject else 0.0

    return recall_at_k, first_hit_applicability


def _compute_mrr(results: list[EvalResult], top_k: int) -> float:
    """Mean reciprocal rank of the expected source within top_k."""
    eligible = [r for r in results if r.status in {"pass", "fail"} and not r.must_reject]
    if not eligible:
        return 0.0
    reciprocal = []
    for result in eligible:
        rank = next(
            (
                index
                for index, source_uri in enumerate(result.hit_source_uris[:top_k], start=1)
                if result.expected_source_uri and source_uri == result.expected_source_uri
            ),
            None,
        )
        reciprocal.append(1.0 / rank if rank else 0.0)
    return sum(reciprocal) / len(reciprocal)


def _compute_condition_coverage(results: list[EvalResult]) -> float:
    """Measure required-condition coverage across all returned evidence."""
    eligible = [r for r in results if r.status in {"pass", "fail"} and not r.must_reject]
    required = [condition for result in eligible for condition in result.expected_conditions]
    covered = sum(1 for result in eligible for condition in result.expected_conditions if condition in result.evidence_content)
    return covered / len(required) if required else 1.0


def _make_retriever(settings: Settings) -> HybridRetriever:
    """Create a retriever from settings, exiting gracefully on failure."""
    try:
        return HybridRetriever(settings)
    except Exception as exc:
        print(f"Error creating retriever: {exc}", file=sys.stderr)
        sys.exit(1)


def _evaluate_queries(
    retriever: HybridRetriever,
    queries: list[EvalQuery],
    top_k: int,
) -> list[EvalResult]:
    """Run each query through the retriever and collect results."""
    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    results: list[EvalResult] = []
    for q in queries:
        start = time.perf_counter()
        try:
            hits, mode, warning = retriever.search(
                q.query, product_type=q.product_type, limit=top_k
            )
            latency = (time.perf_counter() - start) * 1000
        except RetrievalUnavailableError as exc:
            latency = (time.perf_counter() - start) * 1000
            results.append(
                EvalResult(
                    query_id=q.query_id,
                    query=q.query,
                    expected_source_uri=q.expected_source_uri,
                    must_reject=q.must_reject,
                    status="unavailable",
                    detail=f"Retrieval unavailable: {exc}",
                    top_k=top_k,
                    result_count=0,
                    latency_ms=latency,
                    expected_conditions=q.expected_conditions,
                    expected_sections=q.expected_sections,
                    expected_chunk_ids=q.expected_chunk_ids,
                )
            )
            continue

        hit_source_uris = [h.source_uri for h in hits[:top_k]]
        hit_chunk_ids = [h.chunk_id for h in hits[:top_k]]
        first_content = hits[0].content if hits else ""
        all_content = "\n".join(hit.content for hit in hits[:top_k])
        hit_section_paths = [
            path
            for hit in hits[:top_k]
            for path in dict.fromkeys(
                fragment.section_path
                for fragment in hit.fragments
                if fragment.section_path
            )
        ]

        # This evaluator only measures retrieval.  Reject-answer behavior
        # belongs to a service-level test once an answerability policy exists.
        if q.must_reject:
            status = "not_evaluated"
            detail = "Skipped: retrieval-only evaluation cannot measure rejection"
        else:
            # Should return expected source URI in top_k
            source_ok = (
                not q.expected_source_uri
                or q.expected_source_uri in hit_source_uris
            )
            condition_ok = not q.expected_conditions or (
                bool(all_content)
                and all(cond in all_content for cond in q.expected_conditions)
            )
            sections_ok = not q.expected_sections or all(
                section in hit_section_paths for section in q.expected_sections
            )
            chunks_ok = not q.expected_chunk_ids or all(
                chunk_id in hit_chunk_ids for chunk_id in q.expected_chunk_ids
            )
            status = "pass" if source_ok and condition_ok and sections_ok and chunks_ok else "fail"
            failures: list[str] = []
            if not source_ok:
                failures.append(
                    f"expected source '{q.expected_source_uri}', got {hit_source_uris[:3]}"
                )
            if not condition_ok:
                missing = [cond for cond in q.expected_conditions if cond not in all_content]
                failures.append(f"missing conditions {missing}")
            if not sections_ok:
                missing = [section for section in q.expected_sections if section not in hit_section_paths]
                failures.append(f"missing sections {missing}")
            if not chunks_ok:
                missing = [chunk_id for chunk_id in q.expected_chunk_ids if chunk_id not in hit_chunk_ids]
                failures.append(f"missing chunks {missing}")
            detail = (
                f"Found expected source, metadata, and conditions in top-{top_k}"
                if not failures
                else "; ".join(failures)
            )

        results.append(
            EvalResult(
                query_id=q.query_id,
                query=q.query,
                expected_source_uri=q.expected_source_uri,
                must_reject=q.must_reject,
                status=status,
                detail=detail,
                top_k=top_k,
                result_count=len(hits),
                latency_ms=round(latency, 1),
                hit_source_uris=hit_source_uris,
                first_content=first_content,
                evidence_content=all_content,
                expected_conditions=q.expected_conditions,
                expected_sections=q.expected_sections,
                expected_chunk_ids=q.expected_chunk_ids,
                hit_section_paths=hit_section_paths,
                hit_chunk_ids=hit_chunk_ids,
            )
        )
    return results


def _print_results(
    results: list[EvalResult],
    queries: list[EvalQuery],
    top_k: int,
) -> None:
    """Print the evaluation results table and summary metrics."""
    recall, applicability = _compute_recall(results, top_k)
    mrr = _compute_mrr(results, top_k)
    condition_coverage = _compute_condition_coverage(results)

    # Per-query results
    print(f"\n{'=' * 72}")
    print(f"  Evaluation Results (top_k={top_k})")
    print(f"{'=' * 72}")
    print(f"{'Query ID':<16} {'Status':<8} {'Latency':<10} {'Hits':<6} Detail")
    print(f"{'-' * 72}")
    for r in results:
        status_mark = "✓" if r.status == "pass" else "✗"
        print(
            f"{r.query_id:<16} {status_mark:<8} {r.latency_ms:<10.1f} {r.result_count:<6} {r.detail}"
        )

    # Summary metrics
    print(f"\n{'=' * 72}")
    print(f"  Summary")
    print(f"{'=' * 72}")

    all_non_reject = [r for r in results if not r.must_reject]
    all_reject = [r for r in results if r.must_reject]
    available = [r for r in results if r.status in {"pass", "fail"}]
    non_reject = [r for r in available if not r.must_reject]
    unavailable = [r for r in results if r.status == "unavailable"]
    not_evaluated = [r for r in results if r.status == "not_evaluated"]

    print(f"  Total queries:             {len(results)}")
    print(f"  Non-reject queries:         {len(all_non_reject)}")
    print(f"  Must-reject queries:        {len(all_reject)}")
    print(f"  Metric-eligible queries:    {len(available)}")
    print(f"  Unavailable queries:         {len(unavailable)}")
    print(f"  Rejection queries skipped:   {len(not_evaluated)}")
    print(f"  Recall@{top_k}:                 {recall:.2%}  ({sum(1 for r in non_reject if r.expected_source_uri and r.expected_source_uri in r.hit_source_uris)}/{len(non_reject)})")
    print(f"  MRR@{top_k}:                    {mrr:.3f}")
    print(f"  First-hit applicability:    {applicability:.2%}  ({sum(1 for r in non_reject if not r.expected_conditions or all(c in r.first_content for c in r.expected_conditions))}/{len(non_reject)})")
    print(f"  Condition coverage:         {condition_coverage:.2%}")
    average_latency = sum(r.latency_ms for r in results) / len(results) if results else 0.0
    pass_count = sum(1 for r in results if r.status == "pass")
    pass_rate = pass_count / len(available) if available else 0.0
    print(f"  Average latency:            {average_latency:.1f} ms")
    print(f"  Pass rate:                  {pass_count}/{len(available)} = {pass_rate:.2%}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate RAG retrieval performance against a labeled query set."
    )
    parser.add_argument(
        "--query-set",
        type=Path,
        required=True,
        help="Path to JSON query set file",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=4,
        help="Top-K for Recall@K evaluation (default: 4)",
    )
    args = parser.parse_args()

    if args.top_k < 1:
        parser.error("--top-k must be >= 1")

    if not args.query_set.exists():
        print(f"Query set not found: {args.query_set}", file=sys.stderr)
        sys.exit(1)

    queries = load_query_set(args.query_set)
    settings = Settings.from_env()
    retriever = _make_retriever(settings)
    results = _evaluate_queries(retriever, queries, args.top_k)
    _print_results(results, queries, args.top_k)

    # Exit with non-zero code if any query failed
    failures = [r for r in results if r.status == "fail"]
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
