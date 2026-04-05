"""CLI for developer assistant with file tools via MCP + OpenAI function calling."""

import asyncio
import json
import os
import sys
from pathlib import Path

from openai import OpenAI
from rich.console import Console
from rich.markdown import Markdown

from aiadvent.agent.mcp import MCPClient
from aiadvent.agent.mcp.config import MCPServerConfig

PROJECT_ROOT = Path(__file__).resolve().parents[3]
FILES_SERVER = str(Path(__file__).resolve().parents[1] / "mcp_server" / "files_server.py")
GIT_SERVER = str(Path(__file__).resolve().parents[1] / "mcp_server" / "git_server.py")

SYSTEM_PROMPT = """Ты — ассистент разработчика проекта. У тебя есть доступ к файлам проекта через инструменты.

Правила:
- Когда пользователь задаёт вопрос о коде — сам ищи и читай нужные файлы, не проси пользователя
- Для поиска использований — используй search_in_files, затем read_file для контекста
- Для генерации документации — сначала прочитай актуальный код, потом пиши файл
- Отвечай на языке вопроса
- При записи файлов показывай что именно было записано
- Можешь вызывать несколько инструментов последовательно для сложных задач"""

MAX_TOOL_ROUNDS = 10


def _select_model():
    """Select OpenAI model. Returns (api_key, model) or None."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("Error: set OPENAI_API_KEY environment variable")
        return None
    print("\nModel: 1-gpt-4o-mini  2-gpt-4o")
    while True:
        m = input("Choice [1]: ").strip() or "1"
        models = {"1": "gpt-4o-mini", "2": "gpt-4o"}
        if m in models:
            return api_key, models[m]
        print("Invalid.")


async def _connect_mcp(server_path: str) -> MCPClient:
    client = MCPClient()
    await client.connect_stdio(command=sys.executable, args=[server_path])
    return client


def _mcp_tools_to_openai(mcp_tools: list) -> list:
    """Convert MCP tool definitions to OpenAI function calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        }
        for t in mcp_tools
    ]


async def _execute_tool(name: str, arguments: dict, clients: dict[str, MCPClient]) -> str:
    """Execute a tool call against the right MCP client."""
    for client in clients.values():
        try:
            return await client.call_tool(name, arguments)
        except Exception:
            continue
    return f"Error: tool '{name}' not found"


async def _tool_calling_loop(client: OpenAI, model: str, messages: list, tools: list, mcp_clients: dict, console: Console) -> str:
    """Run the tool calling loop: LLM → tool calls → LLM → ... → text response."""
    for _ in range(MAX_TOOL_ROUNDS):
        response = client.chat.completions.create(
            model=model, messages=messages, tools=tools,
        )
        msg = response.choices[0].message

        # No tool calls — return text
        if not msg.tool_calls:
            return msg.content or ""

        # Append assistant message with tool calls
        messages.append(msg)

        # Execute each tool call
        for tc in msg.tool_calls:
            fn = tc.function
            console.print(f"  🔧 {fn.name}({fn.arguments})", style="dim")
            args = json.loads(fn.arguments)
            result = await _execute_tool(fn.name, args, mcp_clients)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": str(result).encode("utf-8", errors="replace").decode("utf-8"),
            })

    return "⚠️ Reached tool call limit. Partial results above."


async def run_assistant():
    result = _select_model()
    if not result:
        return
    api_key, model = result

    console = Console()
    openai_client = OpenAI(api_key=api_key)

    # Connect MCP servers
    mcp_clients = {}
    all_tools = []
    for name, path in [("files", FILES_SERVER), ("git", GIT_SERVER)]:
        try:
            c = await _connect_mcp(path)
            mcp_clients[name] = c
            all_tools.extend(await c.list_tools())
            console.print(f"  ✓ {name} server connected", style="dim green")
        except Exception as e:
            console.print(f"  ⚠ {name} server failed: {e}", style="dim red")

    openai_tools = _mcp_tools_to_openai(all_tools)

    console.print(f"\n🤖 File Assistant ready | {model} | {len(all_tools)} tools", style="bold blue")
    console.print("Type your goal. /help for commands. /exit to quit.\n", style="dim")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    try:
        while True:
            user_input = input("> ").strip()
            if not user_input:
                continue
            if user_input in ("/exit", "/quit"):
                break
            if user_input == "/help":
                console.print(Markdown(
                    "**Commands:** `/exit` — quit, `/clear` — reset conversation, `/tools` — list tools\n\n"
                    "**Examples:**\n"
                    "- найди все места где используется MCPClient\n"
                    "- сгенерируй changelog на основе текущего кода\n"
                    "- проверь все MCP серверы на соответствие единому стилю"
                ))
                continue
            if user_input == "/clear":
                messages = [{"role": "system", "content": SYSTEM_PROMPT}]
                console.print("✓ Conversation cleared.\n", style="dim")
                continue
            if user_input == "/tools":
                for t in all_tools:
                    console.print(f"  • {t['name']} — {t['description']}", style="dim")
                print()
                continue

            messages.append({"role": "user", "content": user_input})

            console.print("🔍 Working...", style="dim")
            try:
                answer = await _tool_calling_loop(
                    openai_client, model, messages, openai_tools, mcp_clients, console,
                )
                messages.append({"role": "assistant", "content": answer})
                console.print()
                console.print(Markdown(answer))
                console.print()
            except Exception as e:
                console.print(f"❌ Error: {e}", style="bold red")

    except KeyboardInterrupt:
        print()
    finally:
        for c in mcp_clients.values():
            try:
                await c.disconnect()
            except BaseException:
                pass
        print("Goodbye!")


def start():
    asyncio.run(run_assistant())


def main():
    if len(sys.argv) < 2 or sys.argv[1] != "start":
        print("Usage: assistant start")
        return
    start()


if __name__ == "__main__":
    main()
