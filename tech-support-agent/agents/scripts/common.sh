#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
RUNTIME_DIR="$REPO_ROOT/backend/data/dev-runtime"
BACKEND_PID_FILE="$RUNTIME_DIR/backend.pid"
FRONTEND_PID_FILE="$RUNTIME_DIR/frontend.pid"
DOMAIN_MCP_PID_FILE="$RUNTIME_DIR/support-domain-mcp.pid"
BACKEND_LOG_FILE="$RUNTIME_DIR/backend.log"
FRONTEND_LOG_FILE="$RUNTIME_DIR/frontend.log"
DOMAIN_MCP_LOG_FILE="$RUNTIME_DIR/support-domain-mcp.log"
ELASTICSEARCH_MODE_FILE="$RUNTIME_DIR/elasticsearch.mode"
COMPOSE_FILE="$REPO_ROOT/docker-compose.elasticsearch.yml"
BACKEND_EXECUTABLE="$REPO_ROOT/backend/.venv/bin/tech-support-agent"
BACKEND_PROCESS_MATCH="backend/.venv/bin/tech-support-agent"
FRONTEND_PROCESS_MATCH="frontend-app/node_modules/next/dist/bin/next dev --webpack"
DOMAIN_MCP_EXECUTABLE="$REPO_ROOT/backend/.venv/bin/support-domain-mcp"
DOMAIN_MCP_PROCESS_MATCH="backend/.venv/bin/support-domain-mcp"

BACKEND_HOST=""
BACKEND_PORT=""
FRONTEND_HOST=""
FRONTEND_PORT=""
ELASTICSEARCH_URL=""
ELASTICSEARCH_RUN_MODE=""
LOG_MCP_ENABLED="false"
LOG_MCP_URL=""

fail() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

info() {
  printf '%s\n' "$*"
}

require_macos() {
  [[ "$(uname -s)" == "Darwin" ]] || fail 'This project supports macOS only.'
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "Required command not found: $1"
}

is_interactive_terminal() {
  [[ -t 0 && -t 1 ]]
}

require_node_toolchain() {
  require_macos
  require_command node
  require_command npm
  require_command curl

  local node_major
  node_major="$(node -p 'process.versions.node.split(".")[0]')"
  [[ "$node_major" =~ ^[0-9]+$ ]] && (( node_major >= 20 )) \
    || fail 'Node.js 20 or newer is required.'
}

refresh_uv_path() {
  command -v uv >/dev/null 2>&1 && return 0

  local candidate
  for candidate in "${HOME:-}/.local/bin/uv" "${HOME:-}/.cargo/bin/uv"; do
    if [[ -x "$candidate" ]]; then
      PATH="$(dirname "$candidate"):$PATH"
      export PATH
      return 0
    fi
  done
  return 1
}

install_uv() {
  if command -v brew >/dev/null 2>&1; then
    info 'Installing uv with Homebrew...'
    brew install uv
  else
    require_command curl
    info 'Homebrew is unavailable; installing uv with the official Astral installer...'
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi

  hash -r
  refresh_uv_path \
    || fail 'uv installation completed but uv is not on PATH. Open a new terminal and run Bootstrap again.'
}

ensure_uv() {
  local requested_mode="${TECH_SUPPORT_UV_MODE:-}"
  case "$requested_mode" in
    ""|install|require) ;;
    *) fail 'TECH_SUPPORT_UV_MODE must be install or require.' ;;
  esac

  if refresh_uv_path; then
    info "Using uv at $(command -v uv)."
    return
  fi

  case "$requested_mode" in
    install)
      install_uv
      return
      ;;
    require)
      fail 'uv is not installed. Install it first, or rerun with TECH_SUPPORT_UV_MODE=install after user approval.'
      ;;
  esac

  if ! is_interactive_terminal; then
    fail 'uv is not installed. Ask the user before installation, then rerun with TECH_SUPPORT_UV_MODE=install; use require to forbid installation.'
  fi

  local reply
  printf 'uv is not installed. Install it now? [y/N] '
  read -r reply
  case "$reply" in
    y|Y|yes|YES|Yes) install_uv ;;
    *) fail 'uv installation declined. Bootstrap cannot continue.' ;;
  esac
}

refresh_docker_path() {
  command -v docker >/dev/null 2>&1 && return 0
  if [[ -x /Applications/Docker.app/Contents/Resources/bin/docker ]]; then
    PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
    export PATH
    return 0
  fi
  return 1
}

docker_ready() {
  refresh_docker_path \
    && docker compose version >/dev/null 2>&1 \
    && docker info >/dev/null 2>&1
}

wait_for_docker() {
  local timeout_seconds="${1:-180}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if docker_ready; then
      info 'Docker Desktop is ready.'
      return
    fi
    sleep 2
  done
  fail "Docker Desktop did not become ready within ${timeout_seconds}s. Start it manually or rerun with TECH_SUPPORT_ES_MODE=skip."
}

install_or_start_docker() {
  require_command open
  if [[ ! -d /Applications/Docker.app ]]; then
    if ! command -v brew >/dev/null 2>&1; then
      fail 'Homebrew is unavailable. Install Docker Desktop from https://www.docker.com/products/docker-desktop/, then retry.'
    fi
    info 'Installing Docker Desktop with Homebrew...'
    brew install --cask docker
  fi

  info 'Opening Docker Desktop...'
  open -a Docker
  wait_for_docker 180
}

resolve_elasticsearch_mode() {
  local requested_mode="${TECH_SUPPORT_ES_MODE:-}"
  case "$requested_mode" in
    ""|install|skip|require) ;;
    *) fail 'TECH_SUPPORT_ES_MODE must be install, skip, or require.' ;;
  esac

  if [[ "$requested_mode" == "skip" ]]; then
    ELASTICSEARCH_RUN_MODE="skip"
    return
  fi

  if docker_ready; then
    ELASTICSEARCH_RUN_MODE="docker"
    return
  fi

  case "$requested_mode" in
    install)
      install_or_start_docker
      ELASTICSEARCH_RUN_MODE="docker"
      return
      ;;
    require)
      fail 'Docker Desktop is unavailable. Start it first, or rerun with TECH_SUPPORT_ES_MODE=skip to disable Elasticsearch.'
      ;;
  esac

  if ! is_interactive_terminal; then
    fail 'Docker Desktop is unavailable. Ask the user whether to install/start it or skip Elasticsearch, then rerun with TECH_SUPPORT_ES_MODE=install or skip.'
  fi

  local reply
  printf 'Docker Desktop is unavailable. Install/start it for Elasticsearch, or skip Elasticsearch? [i/s] '
  read -r reply
  case "$reply" in
    i|I|install|INSTALL|Install)
      install_or_start_docker
      ELASTICSEARCH_RUN_MODE="docker"
      ;;
    s|S|skip|SKIP|Skip)
      ELASTICSEARCH_RUN_MODE="skip"
      ;;
    *)
      fail 'No Elasticsearch mode selected. Nothing was installed or started.'
      ;;
  esac
}

record_elasticsearch_mode() {
  ensure_runtime_dir
  printf '%s\n' "$ELASTICSEARCH_RUN_MODE" >"$ELASTICSEARCH_MODE_FILE"
}

require_env_file() {
  [[ -f "$REPO_ROOT/.env" ]] \
    || fail 'Missing .env. Create it with: cp .env.example .env, then fill the required values.'
}

require_bootstrap() {
  [[ -x "$REPO_ROOT/backend/.venv/bin/python" && -x "$BACKEND_EXECUTABLE" ]] \
    || fail 'Backend dependencies are missing. Run agents/scripts/bootstrap-dev.sh first.'
  [[ -f "$REPO_ROOT/frontend-app/node_modules/next/dist/bin/next" ]] \
    || fail 'Frontend dependencies are missing. Run agents/scripts/bootstrap-dev.sh first.'
}

require_domain_mcp_bootstrap() {
  [[ -x "$DOMAIN_MCP_EXECUTABLE" ]]
}

compose() {
  (
    cd "$REPO_ROOT"
    docker compose -f "$COMPOSE_FILE" "$@"
  )
}

load_runtime_config() {
  local values
  values="$(
    cd "$REPO_ROOT"
    PYTHONPATH="$REPO_ROOT/backend/src" "$REPO_ROOT/backend/.venv/bin/python" -c '
from tech_support_agent.config import Settings
settings = Settings.from_yaml()
print("\t".join((
    settings.server_host,
    str(settings.server_port),
    settings.frontend_host,
    str(settings.frontend_port),
    settings.elasticsearch_url or "",
    str(settings.log_mcp_enabled).lower(),
    settings.log_mcp_url or "",
)))
'
  )" || fail 'Unable to load configuration. Check .env against .env.example without printing its values.'

  IFS=$'\t' read -r BACKEND_HOST BACKEND_PORT FRONTEND_HOST FRONTEND_PORT ELASTICSEARCH_URL LOG_MCP_ENABLED LOG_MCP_URL <<<"$values"
  [[ -n "$BACKEND_HOST" && -n "$BACKEND_PORT" && -n "$FRONTEND_HOST" && -n "$FRONTEND_PORT" ]] \
    || fail 'Configuration did not provide local backend and frontend addresses.'
}

is_local_domain_mcp_url() {
  case "$LOG_MCP_URL" in
    http://127.0.0.1:*/mcp|http://localhost:*/mcp) return 0 ;;
    *) return 1 ;;
  esac
}

domain_mcp_health_url() {
  printf '%s/healthz\n' "${LOG_MCP_URL%/mcp}"
}

start_domain_mcp_if_configured() {
  [[ "$LOG_MCP_ENABLED" == "true" ]] || {
    info 'Log MCP is disabled; support-domain-mcp is not started.'
    return 0
  }

  if ! is_local_domain_mcp_url; then
    info 'Log MCP uses a non-local endpoint; support-domain-mcp is managed outside local scripts.'
    return 0
  fi

  if ! require_domain_mcp_bootstrap; then
    info 'Warning: support-domain-mcp is not installed. Run agents/scripts/bootstrap-dev.sh; Agent will start without a reachable local log MCP.'
    return 0
  fi

  local domain_port
  domain_port="${LOG_MCP_URL#*://}"
  domain_port="${domain_port%%/*}"
  domain_port="${domain_port##*:}"
  if ! [[ "$domain_port" =~ ^[0-9]+$ ]]; then
    info 'Warning: LOG_MCP_URL has no valid local port; Agent will start without a managed local log MCP.'
    return 0
  fi
  if lsof -nP -iTCP:"$domain_port" -sTCP:LISTEN >/dev/null 2>&1; then
    info "Warning: support-domain-mcp port $domain_port is already in use and is not managed by this start command."
    return 0
  fi

  info 'Starting support-domain-mcp...'
  (
    cd "$REPO_ROOT"
    nohup "$DOMAIN_MCP_EXECUTABLE" \
      >"$DOMAIN_MCP_LOG_FILE" 2>&1 < /dev/null &
    printf '%s\n' "$!" >"$DOMAIN_MCP_PID_FILE"
  )

  local deadline=$((SECONDS + 30))
  while (( SECONDS < deadline )); do
    if curl --fail --silent --show-error "$(domain_mcp_health_url)" >/dev/null 2>&1; then
      info 'support-domain-mcp is ready.'
      return 0
    fi
    sleep 1
  done

  info 'Warning: support-domain-mcp did not become healthy; stopping it and continuing without local log queries.'
  stop_managed_process 'support-domain-mcp' "$DOMAIN_MCP_PID_FILE" "$DOMAIN_MCP_PROCESS_MATCH"
}

require_local_elasticsearch_config() {
  case "$ELASTICSEARCH_URL" in
    http://localhost:9200|http://127.0.0.1:9200) ;;
    *) fail 'This script manages only local Elasticsearch at localhost:9200. Adjust ELASTICSEARCH_URL or manage the remote service separately.' ;;
  esac
}

ensure_runtime_dir() {
  mkdir -p "$RUNTIME_DIR"
}

read_pid() {
  local pid_file="$1"
  [[ -f "$pid_file" ]] || return 1
  local pid
  pid="$(<"$pid_file")"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  printf '%s\n' "$pid"
}

is_expected_process() {
  local pid="$1"
  local expected="$2"
  kill -0 "$pid" >/dev/null 2>&1 || return 1
  local command_line
  command_line="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  [[ "$command_line" == *"$expected"* ]]
}

remove_stale_pid_file() {
  local pid_file="$1"
  local expected="$2"
  local pid
  if ! pid="$(read_pid "$pid_file")"; then
    rm -f "$pid_file"
    return
  fi
  if ! kill -0 "$pid" >/dev/null 2>&1; then
    rm -f "$pid_file"
    return
  fi
  is_expected_process "$pid" "$expected" \
    || fail "PID file $pid_file points to an unexpected live process; refusing to manage it."
}

require_port_available() {
  local port="$1"
  local service="$2"
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    fail "$service port $port is already in use. Stop that service manually or use restart-dev.sh for a managed process."
  fi
}

wait_for_http() {
  local label="$1"
  local url="$2"
  local timeout_seconds="${3:-60}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if curl --fail --silent --show-error "$url" >/dev/null 2>&1; then
      info "$label is ready."
      return 0
    fi
    sleep 1
  done
  fail "$label did not become ready within ${timeout_seconds}s. Inspect logs in backend/data/dev-runtime/."
}

stop_managed_process() {
  local name="$1"
  local pid_file="$2"
  local expected="$3"
  local pid
  if ! pid="$(read_pid "$pid_file")"; then
    rm -f "$pid_file"
    info "$name is not running."
    return
  fi
  if ! kill -0 "$pid" >/dev/null 2>&1; then
    rm -f "$pid_file"
    info "$name is not running."
    return
  fi
  is_expected_process "$pid" "$expected" \
    || fail "$name PID $pid is not the expected project process; refusing to terminate it."

  kill -TERM "$pid"
  local deadline=$((SECONDS + 10))
  while kill -0 "$pid" >/dev/null 2>&1 && (( SECONDS < deadline )); do
    sleep 1
  done
  if kill -0 "$pid" >/dev/null 2>&1; then
    kill -KILL "$pid"
  fi
  rm -f "$pid_file"
  info "$name stopped."
}

print_managed_status() {
  local name="$1"
  local pid_file="$2"
  local expected="$3"
  local pid
  if ! pid="$(read_pid "$pid_file")"; then
    printf '%s: stopped\n' "$name"
    return
  fi
  if is_expected_process "$pid" "$expected"; then
    printf '%s: running (pid %s)\n' "$name" "$pid"
    return
  fi
  printf '%s: stale or unexpected PID file (%s)\n' "$name" "$pid"
}
