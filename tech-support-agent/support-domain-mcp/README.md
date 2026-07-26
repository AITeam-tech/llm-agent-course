# support-domain-mcp

`support-domain-mcp` is the technical-support domain MCP gateway. It exposes
`search_logs` to the Agent through Streamable HTTP. Upstream, it calls an
official Alibaba Cloud Observability MCP over either Streamable HTTP or stdio.

## Local Run

All local settings live in the repository root `.env`. Set `LOG_MCP_ENABLED=true`
and an explicit `SUPPORT_DOMAIN_MCP_ALLOWED_LOG_TARGETS` JSON allowlist. For the
official Go binary, set its absolute path and its documented stdio arguments:

```dotenv
UPSTREAM_OBSERVABILITY_MCP_TRANSPORT=stdio
UPSTREAM_OBSERVABILITY_MCP_COMMAND=/Users/<user>/alibabacloud-observability-mcp-server/alibabacloud-observability-mcp-server
UPSTREAM_OBSERVABILITY_MCP_ARGS=["start", "--stdio"]
ALIBABA_CLOUD_ACCESS_KEY_ID=...
ALIBABA_CLOUD_ACCESS_KEY_SECRET=...
```

The two AccessKey variables authenticate the official MCP to Alibaba Cloud. The
other values select the local process and constrain which SLS data the domain
tool may query; they are not additional cloud credentials. For a managed
official endpoint, use `UPSTREAM_OBSERVABILITY_MCP_TRANSPORT=streamable_http`
and `UPSTREAM_OBSERVABILITY_MCP_URL` instead.

The normal local entry point is the repository bootstrap and development
scripts. Bootstrap installs this package, without a second dependency resolve,
into the backend's locked Python environment; the MCP still runs as an
independent process:

```bash
agents/scripts/bootstrap-dev.sh
agents/scripts/start-dev.sh
agents/scripts/status-dev.sh
```

For manual diagnosis after Bootstrap, run:

```bash
backend/.venv/bin/support-domain-mcp
```

The MCP endpoint is `http://127.0.0.1:8001/mcp`; liveness is
`http://127.0.0.1:8001/healthz`.

For Docker, run `docker compose --env-file ../.env up --build` when using a
managed/remote Streamable HTTP upstream. For a local Go stdio upstream, include
the official binary in the same container image or run this service directly on
the host; stdio cannot cross a container boundary. The supplied Dockerfile does
not include the official binary and Compose intentionally does not pass AK/SK.

## ECS

Deploy the Agent and this service as separate private services. When using a
managed HTTP upstream, allow only Agent -> domain MCP -> official MCP network
paths and bind the SLS read-only RAM Role only to the official MCP runtime. When
using the official Go stdio binary, the domain service launches it locally in
the same ECS instance or container; use an ECS RAM Role so no AccessKey is
present in the deployment configuration. Use the SLS intranet endpoint, private
DNS/security groups, and mTLS or workload identity at the service boundary.
