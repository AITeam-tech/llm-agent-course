#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_macos
require_node_toolchain
require_env_file
load_runtime_config
require_bootstrap
ensure_runtime_dir

remove_stale_pid_file "$BACKEND_PID_FILE" "$BACKEND_PROCESS_MATCH"
remove_stale_pid_file "$FRONTEND_PID_FILE" "$FRONTEND_PROCESS_MATCH"
remove_stale_pid_file "$DOMAIN_MCP_PID_FILE" "$DOMAIN_MCP_PROCESS_MATCH"

if [[ -f "$BACKEND_PID_FILE" ]] || [[ -f "$FRONTEND_PID_FILE" ]] || [[ -f "$DOMAIN_MCP_PID_FILE" ]]; then
  fail 'A managed development service is already running. Use agents/scripts/status-dev.sh or restart-dev.sh.'
fi

require_port_available "$BACKEND_PORT" 'Backend'
require_port_available "$FRONTEND_PORT" 'Frontend'

resolve_elasticsearch_mode
record_elasticsearch_mode
if [[ "$ELASTICSEARCH_RUN_MODE" == "docker" ]]; then
  require_local_elasticsearch_config
  info 'Starting local Elasticsearch...'
  compose up -d
  wait_for_http 'Elasticsearch' 'http://localhost:9200/_cluster/health?wait_for_status=yellow&timeout=1s' 90
else
  info 'Elasticsearch is skipped. RAG indexing and knowledge retrieval will be unavailable.'
fi

start_domain_mcp_if_configured

info 'Starting backend...'
(
  cd "$REPO_ROOT/backend"
  if [[ "$ELASTICSEARCH_RUN_MODE" == "skip" ]]; then
    ELASTICSEARCH_URL='' nohup "$BACKEND_EXECUTABLE" \
      >"$BACKEND_LOG_FILE" 2>&1 < /dev/null &
  else
    nohup "$BACKEND_EXECUTABLE" \
      >"$BACKEND_LOG_FILE" 2>&1 < /dev/null &
  fi
  printf '%s\n' "$!" >"$BACKEND_PID_FILE"
)
wait_for_http 'Backend' "http://$BACKEND_HOST:$BACKEND_PORT/api/v1/conversations" 90

info 'Starting frontend...'
(
  cd "$REPO_ROOT/frontend-app"
  TECH_SUPPORT_DETACH_FRONTEND=true \
    TECH_SUPPORT_FRONTEND_CHILD_PID_FILE="$FRONTEND_PID_FILE" \
    nohup node scripts/run-next.mjs dev \
    >"$FRONTEND_LOG_FILE" 2>&1 < /dev/null &
)
wait_for_http 'Frontend' "http://$FRONTEND_HOST:$FRONTEND_PORT/" 90

info "Development environment is ready at http://$FRONTEND_HOST:$FRONTEND_PORT/."
