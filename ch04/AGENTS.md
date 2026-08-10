# Chapter 4 RAG

This directory is a self-contained RAG example. It supports macOS and Windows
with Python 3.11+ and uses Elasticsearch plus Alibaba Cloud Bailian embedding
and reranking APIs.

## Setup

1. Copy `.env.example` to `.env` and set the LLM variables plus
   `ELASTICSEARCH_URL`, `ELASTICSEARCH_USERNAME`, and
   `ELASTICSEARCH_PASSWORD` locally. Never
   commit, print, or copy credentials into source, tests, or documentation.
2. Run `uv sync --extra dev`, then `uv run python -m ch04_rag.index_knowledge
   --source knowledge --full-rebuild`.
3. Run `uv run uvicorn ch04_rag.app:app --host 127.0.0.1 --port 8014`.

## Validation

- Unit and API tests: `uv run pytest`
- Real RAG verification requires a running Elasticsearch, downloaded BGE
  models, and valid local `LLM_*` configuration. It may call a paid model API.

## Data Boundary

`.env`, `data/`, logs, and virtual environments are local runtime data. Do not
add them to version control. Do not import code from other chapter directories.

## Indexing And Citations

- `--full-rebuild` deletes the configured index before rebuilding. It is for
  teaching and small experiments; production deployments should validate a
  versioned index and switch an alias only after validation succeeds.
- `source_uri` must be relative to the controlled source root, or an opaque
  external identifier when no root is available. Do not store or expose an
  absolute local path.
- A citation returns `source_version` and fragment-level `section_path`,
  `content_span`, and `source_span`. Both spans use 0-based Unicode code-point
  `[start, end)` offsets; `source_span` is valid only for the cited source
  version.
- Policy Markdown treats h2/h3 changes as chunk boundaries by default. Cross-
  section merging requires an explicit caller decision and must preserve a
  fragment for every source section.
