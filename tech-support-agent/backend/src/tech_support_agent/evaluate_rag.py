from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .config import Settings
from .db import Base, create_session_factory, create_sqlite_engine
from .knowledge import KnowledgeService
from .knowledge_ingest import load_documents_from_paths
from .repository import Repository


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="评测混合知识检索的来源命中率")
    parser.add_argument("--source", required=True, type=Path, help="按分类组织的 Markdown 测试集目录")
    parser.add_argument("--top-k", type=int, default=5, help="判定来源命中的 Top-K")
    parser.add_argument(
        "--sample-per-category",
        type=int,
        default=3,
        help="每个分类参与评测的文档数量；设为 0 时评测全部文档。",
    )
    return parser


def run(argv: Sequence[str] | None = None) -> dict[str, object]:
    args = build_parser().parse_args(argv)
    settings = Settings.from_yaml()
    source_root = args.source.resolve()
    categories = sorted(path for path in source_root.iterdir() if path.is_dir())
    selected_paths: list[Path] = []
    for category in categories:
        documents = sorted(category.glob("*.md"))
        selected_paths.extend(
            documents if args.sample_per_category == 0 else documents[: args.sample_per_category]
        )
    source_documents = load_documents_from_paths(
        [str(path) for path in selected_paths],
        project_key=settings.default_project_key,
    )

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_sqlite_engine(settings.sqlite_path)
    Base.metadata.create_all(engine)
    try:
        service = KnowledgeService(settings, Repository(create_session_factory(engine)))
        category_results: dict[str, dict[str, float | int]] = {}
        reciprocal_ranks: list[float] = []
        hits = 0
        for document in source_documents:
            result = service.search(
                document["title"],
                top_k=args.top_k,
                project_key=settings.default_project_key,
            )
            expected_uri = document["source_uri"]
            rank = next(
                (
                    index
                    for index, item in enumerate(result, start=1)
                    if item["source_uri"] == expected_uri
                ),
                None,
            )
            category = Path(expected_uri).parent.name
            record = category_results.setdefault(category, {"queries": 0, "hits": 0})
            record["queries"] = int(record["queries"]) + 1
            if rank is not None:
                hits += 1
                record["hits"] = int(record["hits"]) + 1
                reciprocal_ranks.append(1.0 / rank)
            else:
                reciprocal_ranks.append(0.0)
        for record in category_results.values():
            record["recall_at_k"] = round(
                int(record["hits"]) / max(int(record["queries"]), 1), 4
            )
    finally:
        engine.dispose()

    total = len(source_documents)
    return {
        "index_alias": settings.rag.read_alias,
        "embedding_model_id": settings.rag.embedding_model_id,
        "reranker_model_id": settings.rag.reranker_model_id,
        "query_count": total,
        "top_k": args.top_k,
        "recall_at_k": round(hits / max(total, 1), 4),
        "mrr": round(sum(reciprocal_ranks) / max(total, 1), 4),
        "categories": category_results,
    }


def main() -> None:
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=2))
    except Exception as exc:
        raise SystemExit(f"RAG 评测失败：{exc}") from exc


if __name__ == "__main__":
    main()
