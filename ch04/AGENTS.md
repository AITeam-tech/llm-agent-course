# Chapter 4 RAG

This directory is a self-contained RAG example. It supports macOS and Windows
with Python 3.11+ and uses Elasticsearch plus local BGE models.

## Setup

1. Copy `.env.example` to `.env` and set the LLM variables locally. Never
   commit, print, or copy credentials into source, tests, or documentation.
2. Follow `infra/elasticsearch/AGENTS.md` to start Elasticsearch.
3. Run `uv sync --extra dev`, then `uv run python -m ch04_rag.index_knowledge
   --source knowledge --full-rebuild`.
4. Run `uv run uvicorn ch04_rag.app:app --host 127.0.0.1 --port 8014`.

## Validation

- Unit and API tests: `uv run pytest`
- Real RAG verification requires a running Elasticsearch, downloaded BGE
  models, and valid local `LLM_*` configuration. It may call a paid model API.

## Data Boundary

`.env`, `data/`, logs, virtual environments, and Elasticsearch volumes are
local runtime data. Do not add them to version control. Do not import code from
other chapter directories.
