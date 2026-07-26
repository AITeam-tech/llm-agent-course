#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

require_macos
print_managed_status 'Backend' "$BACKEND_PID_FILE" "$BACKEND_PROCESS_MATCH"
print_managed_status 'Frontend' "$FRONTEND_PID_FILE" "$FRONTEND_PROCESS_MATCH"
print_managed_status 'support-domain-mcp' "$DOMAIN_MCP_PID_FILE" "$DOMAIN_MCP_PROCESS_MATCH"

recorded_es_mode=""
if [[ -f "$ELASTICSEARCH_MODE_FILE" ]]; then
  recorded_es_mode="$(<"$ELASTICSEARCH_MODE_FILE")"
fi
if [[ "$recorded_es_mode" == "skip" ]]; then
  info 'Elasticsearch: skipped for the managed backend; RAG is unavailable.'
elif docker_ready; then
  if command -v curl >/dev/null 2>&1 \
    && curl --fail --silent 'http://localhost:9200/_cluster/health' >/dev/null 2>&1; then
    info 'Elasticsearch: running.'
  else
    info 'Elasticsearch: unavailable (Docker is ready, but the service is not healthy).'
  fi
  compose ps --format '{{.Name}}: {{.Status}}' 2>/dev/null || true
else
  info 'Elasticsearch: unavailable (Docker Desktop is not ready).'
fi

if [[ -x "$REPO_ROOT/backend/.venv/bin/python" && -f "$REPO_ROOT/.env" ]] \
  && command -v curl >/dev/null 2>&1; then
  if load_runtime_config; then
    curl --fail --silent "http://$BACKEND_HOST:$BACKEND_PORT/api/v1/conversations" >/dev/null 2>&1 \
      && info 'Backend HTTP health: ready.' \
      || info 'Backend HTTP health: unavailable.'
    curl --fail --silent "http://$FRONTEND_HOST:$FRONTEND_PORT/" >/dev/null 2>&1 \
      && info 'Frontend HTTP health: ready.' \
      || info 'Frontend HTTP health: unavailable.'
    if [[ "$LOG_MCP_ENABLED" != "true" ]]; then
      info 'Log MCP: disabled.'
    elif ! is_local_domain_mcp_url; then
      info 'Log MCP: configured for a non-local endpoint; local process is not managed.'
    else
      curl --fail --silent "$(domain_mcp_health_url)" >/dev/null 2>&1 \
        && info 'support-domain-mcp HTTP health: ready.' \
        || info 'support-domain-mcp HTTP health: unavailable; Agent remains available but log queries will fail.'
    fi
  fi
fi
