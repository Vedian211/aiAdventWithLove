"""MCP Server for Git operations: branch, diff, file listing."""

import asyncio
import json
import subprocess
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

app = Server("git-server")


def _run_git(*args):
    try:
        result = subprocess.run(
            ["git"] + list(args),
            capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip() if result.returncode == 0 else f"Error: {result.stderr.strip()}"
    except Exception as e:
        return f"Error: {e}"


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="git_branch",
            description="Get current git branch name",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        Tool(
            name="git_diff",
            description="Get git diff stat of current changes",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        Tool(
            name="git_list_files",
            description="List tracked files in the repository",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "git_branch":
        result = _run_git("rev-parse", "--abbrev-ref", "HEAD")
    elif name == "git_diff":
        result = _run_git("diff", "--stat")
        if not result:
            result = "No uncommitted changes."
    elif name == "git_list_files":
        result = _run_git("ls-files")
    else:
        result = json.dumps({"error": f"Unknown tool: {name}"})

    return [TextContent(type="text", text=result)]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
