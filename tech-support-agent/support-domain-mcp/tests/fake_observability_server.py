from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse


def main() -> None:
    server = FastMCP(
        "fake-observability-mcp",
        host="127.0.0.1",
        port=int(os.environ["FAKE_OBSERVABILITY_MCP_PORT"]),
        streamable_http_path="/streamhttp",
        stateless_http=True,
    )

    @server.tool(name="sls_execute_sql", structured_output=True)
    async def sls_execute_sql(
        regionId: str,
        project: str,
        logStore: str,
        query: str,
        from_time: str,
        to_time: str,
        limit: int,
    ) -> dict[str, object]:
        if "SELECT count(1) AS total" in query:
            return {"data": [{"total": "1"}], "error": False, "message": "success"}
        return {
            "data": [
                {
                    "__time__": "1783800001",
                    "content": f"[ERROR] {query}",
                    "project": project,
                    "logstore": logStore,
                    "region": regionId,
                    "limit": limit,
                    "from_time": from_time,
                    "to_time": to_time,
                }
            ],
            "error": False,
            "message": "success",
        }

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
