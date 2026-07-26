from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .config import Settings
from .db import Base, create_session_factory, create_sqlite_engine
from .knowledge import KnowledgeService
from .rag_models import LocalRagModels
from .repository import Repository, load_documents_from_paths
from .seeds import seed_knowledge_documents


SUPPORTED_SOURCE_SUFFIXES = {".md", ".txt"}


def _expand_source_paths(raw_paths: Sequence[str]) -> list[str]:
    source_paths: list[str] = []
    for raw_path in raw_paths:
        path = Path(raw_path).expanduser().resolve()
        if path.is_file():
            source_paths.append(str(path))
            continue
        if path.is_dir():
            source_paths.extend(
                str(candidate)
                for candidate in sorted(path.rglob("*"))
                if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_SOURCE_SUFFIXES
            )
            continue
        raise ValueError(f"知识源文件或目录不存在：{path}")
    return source_paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="向本地 Elasticsearch 离线写入知识文档")
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        help="知识源文件或目录，可重复传入；支持 .md 和 .txt 文件。",
    )
    parser.add_argument(
        "--full-rebuild",
        action="store_true",
        help="重建知识索引。未指定 --source 时会重建内置种子知识。",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="application.yml 的路径；默认自动定位项目配置文件。",
    )
    parser.add_argument(
        "--prepare-models",
        action="store_true",
        help="显式下载并校验本地 Embedding 与重排模型，不写入知识索引。",
    )
    return parser


def run(argv: Sequence[str] | None = None) -> dict[str, object]:
    args = build_parser().parse_args(argv)
    settings = Settings.from_yaml(config_path=args.config.resolve() if args.config else None)
    if args.prepare_models:
        status = LocalRagModels(settings.rag).prepare_models()
        return {
            "embedding_model_id": status.embedding_model_id,
            "reranker_model_id": status.reranker_model_id,
            "embedding_ready": status.embedding_ready,
            "reranker_ready": status.reranker_ready,
        }
    source_paths = _expand_source_paths(args.source)
    documents = (
        load_documents_from_paths(
            source_paths,
            project_key=settings.default_project_key,
        )
        if source_paths
        else []
    )

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_sqlite_engine(settings.sqlite_path)
    Base.metadata.create_all(engine)
    try:
        repository = Repository(create_session_factory(engine))
        knowledge_service = KnowledgeService(settings, repository)
        if documents or args.full_rebuild:
            result = knowledge_service.reindex(
                knowledge_base_id="kb-tech-support",
                documents=documents,
                full_rebuild=args.full_rebuild,
            )
            indexed_documents = result.indexed_documents
        else:
            knowledge_service.bootstrap_indices()
            indexed_documents = len(seed_knowledge_documents())
    finally:
        engine.dispose()

    return {
        "backend_used": "elastic",
        "indexed_documents": indexed_documents,
        "indexed_chunks": result.indexed_chunks if documents or args.full_rebuild else indexed_documents,
        "index_name": result.index_name if documents or args.full_rebuild else settings.rag.write_alias,
        "source_files": len(source_paths),
        "full_rebuild": args.full_rebuild,
    }


def main() -> None:
    try:
        print(json.dumps(run(), ensure_ascii=False))
    except Exception as exc:
        raise SystemExit(f"离线索引失败：{exc}") from exc


if __name__ == "__main__":
    main()
