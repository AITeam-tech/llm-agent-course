from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .config import Settings, project_root
from .ingest import expand_markdown_sources, load_markdown_documents
from .retrieval import HybridRetriever


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Index Chapter 4 Markdown knowledge into Elasticsearch")
    parser.add_argument(
        "--source",
        type=Path,
        default=project_root() / "knowledge",
        help="A Markdown file or directory. Defaults to this chapter's knowledge directory.",
    )
    parser.add_argument("--full-rebuild", action="store_true", help="Replace the Chapter 4 index.")
    return parser


def run(argv: Sequence[str] | None = None) -> dict[str, object]:
    args = build_parser().parse_args(argv)
    source = args.source.resolve()
    # source_uri 使用 llm-agent-course 作为根路径，跨环境稳定
    documents = load_markdown_documents(expand_markdown_sources(source), source_root=project_root().parent)
    result = HybridRetriever(Settings.from_env()).reindex(documents, full_rebuild=args.full_rebuild)
    return {
        "indexed_documents": result.indexed_documents,
        "indexed_chunks": result.indexed_chunks,
        "index_name": result.index_name,
        "source": str(source),
    }


def main() -> None:
    try:
        print(json.dumps(run(), ensure_ascii=False))
    except ValueError as exc:
        print(f"Invalid --source: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
