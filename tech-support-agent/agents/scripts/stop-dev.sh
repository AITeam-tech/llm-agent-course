#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_macos
stop_managed_process 'Frontend' "$FRONTEND_PID_FILE" "$FRONTEND_PROCESS_MATCH"
stop_managed_process 'Backend' "$BACKEND_PID_FILE" "$BACKEND_PROCESS_MATCH"
stop_managed_process 'support-domain-mcp' "$DOMAIN_MCP_PID_FILE" "$DOMAIN_MCP_PROCESS_MATCH"
info 'Elasticsearch is not stopped; any existing container and index data are preserved.'
