"""MCP server exposing defect-dashboard reporting tools.

Registers three tools and serves them over stdio so an MCP client (e.g. Claude)
can call them. The heavy lifting lives in ``dashboard_client``; the server is a
thin async wrapper that runs the synchronous HTTP client off the event loop.
"""
import asyncio
import json
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from . import dashboard_client as dc

app = Server("defect-dashboard-mcp")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_defect_report",
            description="Full team defect report (mainline status, component-area "
                        "status, and new/unassigned defects grouped by area).",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        Tool(
            name="get_defect_mode_status",
            description="Quick JSON: are mainline and component areas in defect mode?",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        Tool(
            name="get_unassigned_defects",
            description="New/unassigned defects grouped by area.",
            inputSchema={
                "type": "object",
                "properties": {
                    "area": {
                        "type": "string",
                        "description": "Filter to a single area. Omit for all.",
                    },
                },
                "required": [],
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    try:
        if name == "get_defect_report":
            data = await asyncio.to_thread(dc.fetch_report_data)
            return [TextContent(type="text", text=dc.format_report(data))]

        elif name == "get_defect_mode_status":
            data = await asyncio.to_thread(dc.fetch_report_data)
            result = {
                "mainline": {
                    "total": data["mainline_total"],
                    "open_gt_3_weeks": data["mainline_gt3w"],
                    "team_assigned": data["mainline_team_count"],
                    "mode": data["mainline_mode"],
                },
                "component_areas": {
                    "total": data["components_total"],
                    "threshold": data["components_threshold"],
                    "mode": data["components_mode"],
                },
            }
            return [TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "get_unassigned_defects":
            area_filter = (arguments.get("area") or "").strip()
            data = await asyncio.to_thread(dc.fetch_report_data)
            buckets = data["buckets"]
            areas = [area_filter] if area_filter else dc.AREAS_SHOW
            lines: list[str] = []
            for area in areas:
                rows = buckets.get(area, [])
                lines.append(f"{area}: {len(rows)}")
                for row in rows:
                    lines.append(f"  [{row.get('id')}] {row.get('abstract', '')}")
            return [TextContent(type="text", text="\n".join(lines) or "No defects.")]

        return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except Exception as e:  # surface a clean error to the MCP client
        return [TextContent(type="text", text=f"ERROR: {type(e).__name__}: {e}")]


def main() -> None:
    async def _run() -> None:
        async with stdio_server() as (read, write):
            await app.run(read, write, app.create_initialization_options())

    asyncio.run(_run())


if __name__ == "__main__":
    main()
