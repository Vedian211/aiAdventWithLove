"""CLI for developer assistant: RAG over project docs + MCP git context."""

import asyncio
import os
import sys
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.live import Live
from rich.spinner import Spinner

from aiadvent.indexer.loader import load_directory, load_file
from aiadvent.indexer.chunker import chunk_documents
from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import get_llm
from aiadvent.agent.mcp import MCPClient
from aiadvent.agent.mcp.config import MCPServerConfig

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def select_provider_and_model():
    """Select LLM provider and model. Returns (api_key, model, base_url, provider) or None."""
    print("\n=== Select LLM Provider ===")
    print("1. OpenAI")
    print("2. Ollama (local)")

    while True:
        choice = input("\nSelect provider (1/2): ").strip()
        if choice in ("1", "2"):
            break
        print("Invalid choice.")

    if choice == "1":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("Error: Please set OPENAI_API_KEY environment variable")
            return None
        print("\nChoose model:")
        print("1 - gpt-4o-mini")
        print("2 - gpt-4o")
        while True:
            m = input("Enter choice: ").strip()
            models = {"1": "gpt-4o-mini", "2": "gpt-4o"}
            if m in models:
                return api_key, models[m], None, "openai"
            print("Invalid choice.")
    else:
        try:
            import requests
            resp = requests.get("http://localhost:11434/api/tags", timeout=5)
            resp.raise_for_status()
            ollama_models = [m["name"] for m in resp.json().get("models", [])]
        except Exception:
            print("Error: Cannot connect to Ollama. Is it running? (ollama serve)")
            return None
        if not ollama_models:
            print("No models found. Pull one first: ollama pull llama3.2")
            return None
        print("\nAvailable Ollama models:")
        for idx, name in enumerate(ollama_models, 1):
            print(f"  {idx}. {name}")
        while True:
            m = input("\nSelect model: ").strip()
            try:
                model = ollama_models[int(m) - 1]
                return "ollama", model, "http://localhost:11434/v1", "ollama"
            except (ValueError, IndexError):
                print("Invalid choice.")

DEFAULT_INDEX_DIR = str(PROJECT_ROOT / "data" / "project_docs_index")
GIT_SERVER_PATH = str(Path(__file__).resolve().parents[1] / "mcp_server" / "git_server.py")

ASSISTANT_SYSTEM_PROMPT = """Ты — ассистент разработчика проекта. Отвечай на вопросы о проекте, используя предоставленный контекст из документации и git-информацию.

Правила:
- Используй контекст из документации для ответов
- Если есть git-информация, учитывай её
- Отвечай на языке вопроса
- Если информации недостаточно, честно скажи об этом"""


def _get_index_dir(provider: str) -> str:
    return os.path.join(DEFAULT_INDEX_DIR, provider)


def _ensure_index(provider: str) -> VectorStore:
    """Load existing index or build from project docs."""
    store = VectorStore()
    index_dir = _get_index_dir(provider)

    if os.path.exists(os.path.join(index_dir, "index.faiss")):
        store.load(index_dir)
        print(f"✓ RAG index loaded: {store.size} chunks ({provider})")
        return store

    print("📂 Building RAG index from project docs...")
    docs = []

    # Load README
    readme = PROJECT_ROOT / "README.md"
    if readme.exists():
        doc = load_file(str(readme))
        if doc:
            docs.append(doc)

    # Load pyproject.toml
    pyproject = PROJECT_ROOT / "pyproject.toml"
    if pyproject.exists():
        doc = load_file(str(pyproject))
        if doc:
            docs.append(doc)

    # Load scheduler README
    sched_readme = PROJECT_ROOT / "src" / "aiadvent" / "scheduler" / "README.md"
    if sched_readme.exists():
        doc = load_file(str(sched_readme))
        if doc:
            docs.append(doc)

    # Load source code
    src_dir = PROJECT_ROOT / "src" / "aiadvent"
    if src_dir.exists():
        docs.extend(load_directory(str(src_dir)))

    # Load tests
    tests_dir = PROJECT_ROOT / "tests"
    if tests_dir.exists():
        docs.extend(load_directory(str(tests_dir)))

    if not docs:
        print("⚠️  No documents found for indexing.")
        return store

    print(f"   Loaded {len(docs)} files")

    chunks = chunk_documents(docs, strategy="structural")
    # Split oversized chunks (Ollama embed context limit ~8192 tokens ≈ 4000 chars)
    MAX_CHUNK_CHARS = 4000
    split_chunks = []
    for c in chunks:
        if len(c.text) > MAX_CHUNK_CHARS:
            from aiadvent.indexer.chunker import chunk_fixed, Chunk
            from aiadvent.indexer.loader import Document
            sub = chunk_fixed(Document(text=c.text, metadata=c.metadata), chunk_size=MAX_CHUNK_CHARS, overlap=200)
            split_chunks.extend(sub)
        else:
            split_chunks.append(c)
    chunks = split_chunks
    print(f"   {len(chunks)} chunks created")

    embedder = get_embedder(provider)
    if provider == "ollama":
        # Check that embedding model is available
        try:
            import requests
            resp = requests.get("http://localhost:11434/api/tags", timeout=5)
            models = [m["name"] for m in resp.json().get("models", [])]
            has_embed = any("nomic-embed-text" in m for m in models)
            if not has_embed:
                print(f"\n❌ Embedding model not found. Run:")
                print(f"   ollama pull nomic-embed-text")
                return store
        except Exception:
            print(f"\n❌ Cannot connect to Ollama. Is it running? (ollama serve)")
            return store

    try:
        embeddings = embedder.embed([c.text for c in chunks])
    except Exception as e:
        if provider == "ollama":
            print(f"\n❌ Embedding failed. Run: ollama pull nomic-embed-text")
        else:
            print(f"\n❌ Embedding failed. Check OPENAI_API_KEY.")
        print(f"   Error: {e}")
        return store
    print(f"   Embeddings generated ({embedder.dimension()}d)")

    store.build(chunks, embeddings, embedder.name())
    index_dir = _get_index_dir(provider)
    os.makedirs(index_dir, exist_ok=True)
    store.save(index_dir)
    print(f"✓ Index saved: {store.size} chunks")
    return store


async def _get_git_context(mcp_client: MCPClient) -> str:
    """Fetch git context via MCP."""
    parts = []
    try:
        branch = await mcp_client.call_tool("git_branch", {})
        parts.append(f"Git branch: {branch}")
    except Exception:
        pass
    try:
        diff = await mcp_client.call_tool("git_diff", {})
        parts.append(f"Git diff:\n{diff}")
    except Exception:
        pass
    return "\n".join(parts) if parts else ""


async def _init_git_mcp() -> MCPClient:
    """Start and connect to git MCP server."""
    client = MCPClient()
    await client.connect_stdio(
        command=sys.executable,
        args=[GIT_SERVER_PATH],
    )
    return client


def _ask_project(question: str, store: VectorStore, embedder, llm, git_context: str, console: Console):
    """RAG search + git context → LLM → answer."""
    question = question.encode('utf-8', errors='replace').decode('utf-8')
    # RAG search
    query_vec = embedder.embed([question])[0]
    results = store.search(query_vec, top_k=5)
    relevant = [(chunk, dist) for chunk, dist in results if dist <= 1.5]

    context_parts = []
    if relevant:
        for chunk, dist in relevant:
            meta = chunk["metadata"]
            source = f"{meta.get('title', '?')} | {meta.get('section', '')}"
            context_parts.append(f"[{source}]\n{chunk['text']}")

    rag_context = "\n\n---\n\n".join(context_parts) if context_parts else "Релевантная документация не найдена."

    user_prompt = f"Документация проекта:\n{rag_context}"
    if git_context:
        user_prompt += f"\n\nGit контекст:\n{git_context}"
    user_prompt += f"\n\nВопрос: {question}"

    answer = llm.generate(ASSISTANT_SYSTEM_PROMPT, user_prompt)

    console.print(Markdown(answer))

    # Show sources
    if relevant:
        console.print("\n📚 Источники:", style="cyan")
        for chunk, dist in relevant:
            meta = chunk["metadata"]
            console.print(f"   [{dist:.4f}] {meta.get('title', '?')} | {meta.get('section', '')}", style="dim")
    print()


async def run_assistant():
    """Main assistant loop."""
    result = select_provider_and_model()
    if not result:
        return
    api_key, model, base_url, provider = result

    console = Console()

    # Init RAG
    embedder_provider = "ollama" if provider == "ollama" else "openai"
    store = _ensure_index(embedder_provider)
    embedder = get_embedder(embedder_provider)
    llm = get_llm(provider, model=model) if provider == "ollama" else get_llm("openai", model=model)

    # Init Git MCP
    git_client = None
    git_context = ""
    try:
        print("🔌 Connecting to Git MCP server...")
        git_client = await _init_git_mcp()
        git_context = await _get_git_context(git_client)
        print(f"✓ Git MCP connected")
    except Exception as e:
        print(f"⚠️  Git MCP unavailable: {e}")

    console.print(f"\n🤖 Developer Assistant ready. Provider: {provider} | Model: {model}", style="bold blue")
    console.print("Commands: /ask <question> | /reindex | /help | /exit\n", style="dim")

    try:
        while True:
            console.print("> ", style="bold green", end="")
            user_input = input().strip()

            if not user_input:
                continue

            if user_input in ("/exit", "/quit"):
                print("Goodbye!")
                break

            if user_input == "/help":
                print("\n=== Assistant Commands ===")
                print("  /ask <question>  - Ask about the project (uses RAG + git context)")
                print("  /reindex         - Rebuild RAG index from project docs")
                print("  /help            - Show this help")
                print("  /exit            - Exit\n")
                continue

            if user_input == "/reindex":
                import shutil
                index_dir = _get_index_dir(embedder_provider)
                if os.path.exists(index_dir):
                    shutil.rmtree(index_dir)
                store = _ensure_index(embedder_provider)
                continue

            if user_input.startswith("/ask"):
                question = user_input[4:].strip()
                if not question:
                    print("Usage: /ask <your question about the project>\n")
                    continue

                # Refresh git context
                if git_client:
                    try:
                        git_context = await _get_git_context(git_client)
                    except Exception:
                        pass

                console.print("🔍 Searching docs...", style="dim")
                _ask_project(question, store, embedder, llm, git_context, console)
                continue

            print(f"Unknown command. Type /help for available commands.\n")

    except KeyboardInterrupt:
        print("\nGoodbye!")
    finally:
        if git_client:
            await git_client.disconnect()


def start():
    asyncio.run(run_assistant())


def main():
    if len(sys.argv) < 2 or sys.argv[1] != "start":
        print("Usage: assistant start")
        return
    start()


if __name__ == "__main__":
    main()
