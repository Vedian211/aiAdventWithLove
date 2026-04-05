"""MCP Server for Support CRM: users and tickets."""

import asyncio
import json
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

try:
    from . import support_data
except ImportError:
    import support_data  # type: ignore[no-redef]

app = Server("support-crm-server")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_user",
            description="Get user info by ID (name, email, plan, registration date)",
            inputSchema={
                "type": "object",
                "properties": {"user_id": {"type": "integer", "description": "User ID"}},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="get_user_tickets",
            description="Get all support tickets for a user",
            inputSchema={
                "type": "object",
                "properties": {"user_id": {"type": "integer", "description": "User ID"}},
                "required": ["user_id"],
            },
        ),
        Tool(
            name="get_ticket",
            description="Get detailed ticket info including message history",
            inputSchema={
                "type": "object",
                "properties": {"ticket_id": {"type": "integer", "description": "Ticket ID"}},
                "required": ["ticket_id"],
            },
        ),
        Tool(
            name="search_tickets",
            description="Search tickets by status (open/in_progress/resolved) and/or category (connection/rag/auth/memory/server)",
            inputSchema={
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "Filter by status"},
                    "category": {"type": "string", "description": "Filter by category"},
                },
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "get_user":
        result = support_data.get_user(arguments["user_id"])
    elif name == "get_user_tickets":
        result = support_data.get_user_tickets(arguments["user_id"])
    elif name == "get_ticket":
        result = support_data.get_ticket(arguments["ticket_id"])
    elif name == "search_tickets":
        result = support_data.search_tickets(arguments.get("status"), arguments.get("category"))
    else:
        result = {"error": f"Unknown tool: {name}"}

    return [TextContent(type="text", text=json.dumps(result, indent=2, ensure_ascii=False))]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
