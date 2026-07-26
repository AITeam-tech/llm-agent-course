from __future__ import annotations

from mcp.server.fastmcp import FastMCP


def main() -> None:
    server = FastMCP("fake-observability-stdio-mcp")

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

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
