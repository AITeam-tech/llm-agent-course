# AGENTS.md

## Project

This repository contains course chapters. The Chapter 1 FastAPI web app for real-time voice conversations through Qwen Realtime is in `ch01/realtime-voice-agent`. Its `server.py` serves the browser UI in `static/index.html` and forwards audio through a WebSocket endpoint at `/ws`.

## Start the project

Run the application commands from `ch01/realtime-voice-agent`:

```bash
cd ch01/realtime-voice-agent
```

1. Create and activate a virtual environment:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Create the local configuration and set a valid DashScope API key:

   ```bash
   cp .env.example .env
   ```

   Edit `.env` and set `DASHSCOPE_API_KEY`. Never commit or paste this value into source code, logs, issues, or chat messages.

4. Start the web server:

   ```bash
   python server.py
   ```

   Open `http://127.0.0.1:8000` in a browser and grant microphone permission. Set `SERVER_PORT` in `.env` before starting if port 8000 is occupied.

## Verification

Use `python test_api.py` only with a valid local `.env`; it calls the external Qwen Realtime API and may incur usage. For a basic local startup check, run `python server.py` and confirm the home page loads.

## Secret scanning

Install the repository's local secret-scan hook before making commits:

```bash
python3 -m pip install pre-commit
pre-commit install
pre-commit run --all-files
```

GitHub Actions also runs Gitleaks for every push and pull request.

## Configuration and security

- `ch01/realtime-voice-agent/.env.example` is the only environment template that may be committed.
- `.env` and other local `.env.*` files are ignored by `.gitignore`.
- Required setting: `DASHSCOPE_API_KEY`.
- Optional settings: `QWEN_MODEL`, `QWEN_VOICE`, `QWEN_BASE_URL`, and `SERVER_PORT`.
- Do not add API keys, credentials, audio recordings, conversation transcripts, or user-identifying data to fixtures, test output, or documentation.

## Code conventions

- Keep secrets in environment variables and access them through `os.getenv`.
- Keep browser-facing behavior in `static/index.html`; keep API/WebSocket orchestration in `server.py`; keep Qwen protocol code in `qwen_realtime.py`.
- Preserve the current PCM audio format and WebSocket message contract unless the frontend and backend change together.
