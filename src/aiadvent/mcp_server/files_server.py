"""MCP Server for project file operations: read, write, search, list."""

import asyncio
import fnmatch
import json
import os
import re
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

app = Server("files-server")

PROJECT_ROOT = str(Path(__file__).resolve().parents[3])

# Blocked paths (relative to project root)
BLOCKED_PATTERNS = [
    ".env", ".git", ".idea", ".kiro", ".venv", "venv",
    "data", "output", "__pycache__", "*.egg-info",
]

# Writable directories (relative to project root)
WRITABLE_DIRS = ["src", "tests", "docs"]

# Read-only root files (allowed to read, not write)
READABLE_ROOT_FILES = ["pyproject.toml", "README.md", ".gitignore"]


def _is_blocked(rel: str) -> bool:
    parts = Path(rel).parts
    for pat in BLOCKED_PATTERNS:
        if pat in parts or any(fnmatch.fnmatch(p, pat) for p in parts):
            return True
    return False


def _resolve(path: str) -> tuple[str, str | None]:
    """Resolve path to absolute, return (abs_path, error)."""
    abs_path = os.path.normpath(os.path.join(PROJECT_ROOT, path))
    if not abs_path.startswith(PROJECT_ROOT):
        return "", "Access denied: path outside project"
    rel = os.path.relpath(abs_path, PROJECT_ROOT)
    if _is_blocked(rel):
        return "", f"Access denied: {rel} is restricted"
    return abs_path, None


def _can_write(abs_path: str) -> str | None:
    rel = os.path.relpath(abs_path, PROJECT_ROOT)
    parts = Path(rel).parts
    if parts and parts[0] in WRITABLE_DIRS:
        return None
    return f"Write denied: can only write to {', '.join(WRITABLE_DIRS)}"


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="read_file",
            description="Read contents of a project file. Path is relative to project root.",
            inputSchema={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Relative file path, e.g. src/aiadvent/agent/agent.py"}},
                "required": ["path"],
            },
        ),
        Tool(
            name="write_file",
            description="Create or overwrite a file. Only allowed in src/, tests/, docs/. Path is relative to project root.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path"},
                    "content": {"type": "string", "description": "File content to write"},
                },
                "required": ["path", "content"],
            },
        ),
        Tool(
            name="search_in_files",
            description="Search for a regex pattern across project files. Returns matching lines with file paths and line numbers.",
            inputSchema={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regex pattern to search for"},
                    "directory": {"type": "string", "description": "Directory to search in (relative), default: src"},
                    "file_glob": {"type": "string", "description": "File glob filter, e.g. *.py (default: *.py)"},
                },
                "required": ["pattern"],
            },
        ),
        Tool(
            name="list_files",
            description="List files in a project directory. Path is relative to project root.",
            inputSchema={
                "type": "object",
                "properties": {
                    "directory": {"type": "string", "description": "Relative directory path, default: src"},
                    "glob": {"type": "string", "description": "Glob pattern filter, e.g. *.py"},
                },
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    try:
        if name == "read_file":
            result = _read_file(arguments["path"])
        elif name == "write_file":
            result = _write_file(arguments["path"], arguments["content"])
        elif name == "search_in_files":
            result = _search_in_files(
                arguments["pattern"],
                arguments.get("directory", "src"),
                arguments.get("file_glob", "*.py"),
            )
        elif name == "list_files":
            result = _list_files(
                arguments.get("directory", "src"),
                arguments.get("glob"),
            )
        else:
            result = f"Unknown tool: {name}"
    except Exception as e:
        result = f"Error: {e}"

    return [TextContent(type="text", text=result)]


def _read_file(path: str) -> str:
    # Allow readable root files
    if path in READABLE_ROOT_FILES:
        abs_path = os.path.join(PROJECT_ROOT, path)
    else:
        abs_path, err = _resolve(path)
        if err:
            return err
    if not os.path.isfile(abs_path):
        return f"File not found: {path}"
    try:
        content = Path(abs_path).read_text(encoding="utf-8", errors="replace")
        return content.encode("utf-8", errors="replace").decode("utf-8")
    except Exception as e:
        return f"Error reading file: {e}"


def _write_file(path: str, content: str) -> str:
    abs_path, err = _resolve(path)
    if err:
        return err
    err = _can_write(abs_path)
    if err:
        return err
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    Path(abs_path).write_text(content, encoding="utf-8")
    return json.dumps({"written": path, "bytes": len(content.encode("utf-8"))})


def _search_in_files(pattern: str, directory: str, file_glob: str) -> str:
    abs_dir, err = _resolve(directory)
    if err:
        return err
    if not os.path.isdir(abs_dir):
        return f"Directory not found: {directory}"

    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error as e:
        return f"Invalid regex: {e}"

    matches = []
    for root, _, files in os.walk(abs_dir):
        rel_root = os.path.relpath(root, PROJECT_ROOT)
        if _is_blocked(rel_root):
            continue
        for fname in fnmatch.filter(files, file_glob):
            fpath = os.path.join(root, fname)
            rel_path = os.path.relpath(fpath, PROJECT_ROOT)
            try:
                with open(fpath, encoding="utf-8", errors="replace") as f:
                    for lineno, line in enumerate(f, 1):
                        if regex.search(line):
                            matches.append(f"{rel_path}:{lineno}: {line.rstrip()}".encode("utf-8", errors="replace").decode("utf-8"))
                            if len(matches) >= 100:
                                matches.append("... (truncated at 100 matches)")
                                return "\n".join(matches)
            except Exception:
                continue

    return "\n".join(matches) if matches else "No matches found."


def _list_files(directory: str, glob_pattern: str | None) -> str:
    abs_dir, err = _resolve(directory)
    if err:
        return err
    if not os.path.isdir(abs_dir):
        return f"Directory not found: {directory}"

    files = []
    for root, dirs, filenames in os.walk(abs_dir):
        rel_root = os.path.relpath(root, PROJECT_ROOT)
        if _is_blocked(rel_root):
            dirs.clear()
            continue
        for fname in filenames:
            if glob_pattern and not fnmatch.fnmatch(fname, glob_pattern):
                continue
            files.append(os.path.relpath(os.path.join(root, fname), PROJECT_ROOT))
            if len(files) >= 200:
                files.append("... (truncated at 200 files)")
                return "\n".join(files)

    return "\n".join(files) if files else "No files found."


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
