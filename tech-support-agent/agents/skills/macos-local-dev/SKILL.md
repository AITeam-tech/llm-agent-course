---
name: macos-local-dev
description: Manage this repository's macOS local development environment, including authorized dependency bootstrap, optional Elasticsearch, the support-domain MCP service, start, stop, restart, and health status. Use when an agent must install dependencies or control local backend, frontend, Elasticsearch, or the domain MCP service.
---

# macOS Local Development

Use this skill only on macOS. The project relies on macOS NaturalLanguage embedding and does not support Linux or Windows.

Do not read, print, copy, or modify the values in the root `.env`. When it is missing, stop and tell the user to create it from `.env.example`; do not invent configuration.

Run all commands from the repository root. Installing `uv` or Docker Desktop requires explicit user approval. An Agent must ask before installation and must pass the resulting choice with the command-scoped controls below; never add those controls to `.env` or `.env.example`.

| Request | Command |
| --- | --- |
| First local setup or dependency refresh | `agents/scripts/bootstrap-dev.sh` |
| Start backend, frontend, optional ES, and enabled local MCP | `agents/scripts/start-dev.sh` |
| Stop backend, frontend, and managed local MCP | `agents/scripts/stop-dev.sh` |
| Restart backend, frontend, and managed local MCP | `agents/scripts/restart-dev.sh` |
| Inspect service status | `agents/scripts/status-dev.sh` |

## Bootstrap Policy

Run Bootstrap before the first start. It uses `backend/pyproject.toml`, `backend/uv.lock`, and the frontend lockfile to recreate local dependencies. It installs `support-domain-mcp` without resolving dependencies into that same locked backend environment; no virtual environment or tool binary is committed.

- If `uv` already exists, run `agents/scripts/bootstrap-dev.sh` normally.
- In an interactive terminal, missing `uv` causes the script to ask before installation.
- In Agent or non-interactive execution, ask the user first. After approval, run `TECH_SUPPORT_UV_MODE=install agents/scripts/bootstrap-dev.sh`.
- To prohibit installation and require an existing `uv`, run `TECH_SUPPORT_UV_MODE=require agents/scripts/bootstrap-dev.sh`.
- Approved installation prefers `brew install uv`. If Homebrew is unavailable, it uses Astral's official installer.

Start and restart never install or refresh project dependencies. They run the environment already created under `backend/.venv`. When `LOG_MCP_ENABLED=true` and `LOG_MCP_URL` is a local loopback `/mcp` URL, they also attempt to run `support-domain-mcp` as a separately managed process. Its failure only makes log queries unavailable; it must not prevent the Agent backend from starting. Do not invoke `npx next`; use the project scripts so the `/backend` proxy is configured and development mode remains on Webpack.

## Elasticsearch Decision

Docker Desktop and Elasticsearch are optional. When Docker and its daemon are ready, start uses the repository Compose service. Otherwise:

- Interactive execution asks whether to install/start Docker Desktop or skip Elasticsearch.
- An Agent must ask the user before installing Docker Desktop. After approval, run `TECH_SUPPORT_ES_MODE=install agents/scripts/start-dev.sh`.
- If the user chooses the basic non-RAG mode, run `TECH_SUPPORT_ES_MODE=skip agents/scripts/start-dev.sh`.
- To require a ready Docker daemon and fail otherwise, run `TECH_SUPPORT_ES_MODE=require agents/scripts/start-dev.sh`.
- Non-interactive execution without a decision stops with guidance; it never silently installs Docker Desktop.

Pass the same `TECH_SUPPORT_ES_MODE` to `restart-dev.sh` when a non-default decision must survive a restart, for example `TECH_SUPPORT_ES_MODE=skip agents/scripts/restart-dev.sh`.

`skip` leaves the real `.env` unchanged and gives only the backend child process an empty `ELASTICSEARCH_URL`. SQLite, conversations, the API, configured remote LLM chat, and Tablestore memory remain available. RAG indexing and `search_knowledge` are unavailable and return the backend's explicit Elasticsearch-required error.

The scripts retain Elasticsearch and its Docker volume when stopping development services. `status-dev.sh` reports Elasticsearch as running, skipped, or unavailable. Use `agents/Elasticsearch.md` only for explicit index or volume cleanup.

## Capability Levels

| Goal | Required setup | Expected result |
| --- | --- | --- |
| Minimum experience | Bootstrap, root `.env`, then start with ES skipped | Frontend, SQLite conversations, demonstration records, and basic API are available. |
| Real chat | Minimum setup plus complete `LLM_*` values and `LLM_REMOTE_ENABLED=true` | Agent can call the configured remote LLM without Elasticsearch. |
| RAG | Real chat setup plus Docker Desktop and local Elasticsearch | Knowledge indexing and retrieval are available. |
| Long-term memory | Real chat setup plus complete `TABLESTORE_*` and `MEMORY_*`, then `MEMORY_ENABLED=true` | Tablestore memory is available independently of Elasticsearch; bootstrap the target store only after confirmation. |
