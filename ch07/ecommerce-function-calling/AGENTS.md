# AGENTS.md

## Project Scope

This is the standalone runnable example for Chapter 7, "Function Calling and order-query tools". All project-specific code, tests, and documentation stay inside `ch07/ecommerce-function-calling`.

## Runtime

- Python 3.11 or newer.
- Dependencies are managed in `pyproject.toml`.
- The offline demo and tests use in-memory sample orders and do not need network access or credentials.
- The online demo uses an OpenAI-compatible chat-completions endpoint and reads configuration from environment variables.

## Commands

Run these commands from this project directory:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m ecommerce_function_calling.offline_demo
python -m ecommerce_function_calling.agent "为什么我昨天买的东西还没发货？"
pytest
```

## Data And Security

- Never commit real API keys, orders, customer data, transcripts, or logs.
- `customer_id` is trusted Host context. It must never be accepted from model-generated tool arguments.
- This chapter exposes only a read-only query tool. Write tools require explicit confirmation and stronger service-side controls.
