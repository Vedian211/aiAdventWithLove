"""Support assistant HTTP server: RAG over FAQ + MCP CRM context."""

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from aiadvent.indexer.loader import load_directory, load_file
from aiadvent.indexer.chunker import chunk_documents
from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import get_llm, LLM
from aiadvent.agent.mcp import MCPClient

PROJECT_ROOT = Path(__file__).resolve().parents[3]
KB_DIR = PROJECT_ROOT / "data" / "support_kb"
INDEX_DIR = PROJECT_ROOT / "data" / "support_index"
CRM_SERVER_PATH = "aiadvent.mcp_server.support_server"

SYSTEM_PROMPT = """Ты — ассистент службы поддержки продукта AI Advent With Love.

Правила:
- Отвечай на основе предоставленного контекста из базы знаний (FAQ, документация)
- Если есть данные тикета/пользователя — учитывай их при ответе
- Будь вежливым и конкретным
- Если не знаешь ответа — честно скажи и предложи обратиться в поддержку
- Отвечай на языке вопроса"""

# Global state
_store: Optional[VectorStore] = None
_embedder = None
_llm: Optional[LLM] = None
_mcp_client: Optional[MCPClient] = None
_provider: str = "openai"


def _get_index_dir() -> str:
    return str(INDEX_DIR / _provider)


def _build_index() -> VectorStore:
    """Build or load FAQ index."""
    store = VectorStore()
    index_dir = _get_index_dir()

    if os.path.exists(os.path.join(index_dir, "index.faiss")):
        store.load(index_dir)
        return store

    docs = []
    if KB_DIR.exists():
        docs.extend(load_directory(str(KB_DIR)))
    if not docs:
        return store

    chunks = chunk_documents(docs, strategy="structural")
    embedder = get_embedder(_provider)
    embeddings = embedder.embed([c.text for c in chunks])

    store.build(chunks, embeddings, embedder.name())
    os.makedirs(index_dir, exist_ok=True)
    store.save(index_dir)
    return store


async def _init_mcp() -> Optional[MCPClient]:
    """Connect to CRM MCP server."""
    try:
        client = MCPClient()
        await client.connect_stdio(command=sys.executable, args=["-m", CRM_SERVER_PATH])
        return client
    except Exception as e:
        print(f"⚠️  CRM MCP unavailable: {e}")
        return None


async def _get_crm_context(user_id: int = None, ticket_id: int = None) -> str:
    """Fetch user/ticket context via MCP."""
    if not _mcp_client:
        return ""
    parts = []
    try:
        if ticket_id:
            raw = await _mcp_client.call_tool("get_ticket", {"ticket_id": ticket_id})
            ticket = json.loads(raw) if isinstance(raw, str) else raw
            if "error" not in ticket:
                parts.append(f"Тикет #{ticket['id']}: {ticket['subject']} (статус: {ticket['status']}, категория: {ticket['category']})")
                for msg in ticket.get("messages", []):
                    parts.append(f"  [{msg['role']}]: {msg['text']}")
                # also fetch user info from ticket
                if not user_id:
                    user_id = ticket.get("user_id")

        if user_id:
            raw = await _mcp_client.call_tool("get_user", {"user_id": user_id})
            user = json.loads(raw) if isinstance(raw, str) else raw
            if "error" not in user:
                parts.append(f"Пользователь: {user['name']} ({user['email']}), план: {user['plan']}, регистрация: {user['registered_at']}")
    except Exception as e:
        parts.append(f"(Ошибка CRM: {e})")
    return "\n".join(parts)


def _rag_search(question: str) -> tuple[str, list]:
    """Search FAQ index. Returns (context_str, sources)."""
    if not _store or _store.size == 0:
        return "", []

    query_vec = _embedder.embed([question])[0]
    results = _store.search(query_vec, top_k=5)
    relevant = [(c, d) for c, d in results if d <= 1.5]

    if not relevant:
        return "", [{"source": f"{c['metadata'].get('title', '?')} | {c['metadata'].get('section', '')}", "distance": d} for c, d in results]

    context_parts = []
    sources = []
    for chunk, dist in relevant:
        meta = chunk["metadata"]
        label = f"{meta.get('title', '?')} | {meta.get('section', '')}"
        context_parts.append(f"[{label}]\n{chunk['text']}")
        sources.append({"source": label, "distance": round(dist, 4)})

    return "\n\n---\n\n".join(context_parts), sources


# --- FastAPI ---

@asynccontextmanager
async def lifespan(application: FastAPI):
    global _store, _embedder, _llm, _mcp_client, _provider

    _provider = os.getenv("SUPPORT_PROVIDER", "openai")
    model = os.getenv("SUPPORT_MODEL", "gpt-4o-mini" if _provider == "openai" else "llama3.2")

    _embedder = get_embedder(_provider)
    _llm = get_llm(_provider, model=model)
    _store = _build_index()
    print(f"✓ FAQ index: {_store.size} chunks ({_provider})")

    _mcp_client = await _init_mcp()
    if _mcp_client:
        print("✓ CRM MCP connected")

    yield

    if _mcp_client:
        await _mcp_client.disconnect()


app = FastAPI(title="Support Assistant", lifespan=lifespan)


class AskRequest(BaseModel):
    question: Optional[str] = None
    user_id: Optional[int] = None
    ticket_id: Optional[int] = None


class AskResponse(BaseModel):
    answer: str
    sources: list = []
    ticket_context: Optional[str] = None


@app.get("/support/health")
async def health():
    return {
        "status": "ok",
        "faq_chunks": _store.size if _store else 0,
        "crm_connected": _mcp_client is not None,
        "provider": _provider,
    }


@app.post("/support/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    if not _llm:
        raise HTTPException(status_code=503, detail="LLM not initialized")
    if not req.question and not req.ticket_id:
        raise HTTPException(status_code=400, detail="Provide question or ticket_id")

    # 1. CRM context
    crm_context = await _get_crm_context(req.user_id, req.ticket_id)

    # 2. Determine question — use explicit or derive from ticket
    question = req.question
    if not question and req.ticket_id and crm_context:
        question = f"Проанализируй тикет и предложи решение проблемы пользователя"

    # 3. RAG search
    faq_context, sources = _rag_search(question)

    # 4. Build prompt
    user_prompt_parts = []
    if faq_context:
        user_prompt_parts.append(f"База знаний:\n{faq_context}")
    if crm_context:
        user_prompt_parts.append(f"Данные CRM:\n{crm_context}")
    user_prompt_parts.append(f"Вопрос: {question}")

    user_prompt = "\n\n".join(user_prompt_parts)

    # 5. LLM
    answer = _llm.generate(SYSTEM_PROMPT, user_prompt)

    return Response(
        content=json.dumps({"answer": answer, "sources": sources, "ticket_context": crm_context or None}, ensure_ascii=False),
        media_type="application/json",
    )


@app.post("/support/reindex")
async def reindex():
    global _store
    import shutil
    index_dir = _get_index_dir()
    if os.path.exists(index_dir):
        shutil.rmtree(index_dir)
    _store = _build_index()
    return {"status": "ok", "chunks": _store.size}
