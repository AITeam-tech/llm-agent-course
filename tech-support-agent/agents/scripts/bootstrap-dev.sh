#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_macos
require_node_toolchain
ensure_uv

info 'Installing locked backend dependencies...'
(
  cd "$REPO_ROOT/backend"
  uv sync --locked --extra dev
)

info 'Installing support-domain-mcp into the locked backend environment...'
uv pip install \
  --python "$REPO_ROOT/backend/.venv/bin/python" \
  --no-deps \
  --editable "$REPO_ROOT/support-domain-mcp"

info 'Installing locked frontend dependencies...'
(
  cd "$REPO_ROOT/frontend-app"
  npm ci
)

info 'Bootstrap completed. Create and configure .env before starting the backend.'
