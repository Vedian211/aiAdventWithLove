"""Private LLM API Gateway — proxies to Ollama with auth, rate limiting, and context limits."""

from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import StreamingResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from pydantic import BaseModel
from typing import List, Optional
import httpx
import tiktoken
import time

from .config import OLLAMA_BASE_URL, API_KEY, RATE_LIMIT, MAX_CONTEXT_TOKENS

app = FastAPI(title="Private LLM Gateway")
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter

encoding = tiktoken.get_encoding("cl100k_base")


# --- Auth ---

def verify_api_key(request: Request):
    key = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


# --- Rate limit error handler ---

@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return HTTPException(status_code=429, detail="Rate limit exceeded")


# --- Models ---

class Message(BaseModel):
    role: str
    content: str

class ChatRequest(BaseModel):
    model: str
    messages: List[Message]
    stream: Optional[bool] = False
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


# --- Helpers ---

def count_tokens(messages: List[Message]) -> int:
    return sum(len(encoding.encode(m.content)) for m in messages)


# --- Endpoints ---

@app.get("/health")
async def health():
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
            r.raise_for_status()
        return {"status": "ok", "ollama": "connected"}
    except Exception:
        return {"status": "degraded", "ollama": "unreachable"}


@app.get("/v1/models", dependencies=[Depends(verify_api_key)])
async def list_models():
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=10)
        r.raise_for_status()
    models = r.json().get("models", [])
    return {
        "object": "list",
        "data": [
            {"id": m["name"], "object": "model", "owned_by": "local"}
            for m in models
        ],
    }


@app.post("/v1/chat/completions", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
async def chat_completions(req: ChatRequest, request: Request):
    # Context limit check
    token_count = count_tokens(req.messages)
    if token_count > MAX_CONTEXT_TOKENS:
        raise HTTPException(
            status_code=400,
            detail=f"Context too long: {token_count} tokens (max {MAX_CONTEXT_TOKENS})",
        )

    ollama_payload = {
        "model": req.model,
        "messages": [m.model_dump() for m in req.messages],
        "stream": req.stream,
    }
    if req.temperature is not None:
        ollama_payload["options"] = {"temperature": req.temperature}

    # Streaming
    if req.stream:
        async def stream_response():
            async with httpx.AsyncClient() as client:
                async with client.stream(
                    "POST",
                    f"{OLLAMA_BASE_URL}/api/chat",
                    json=ollama_payload,
                    timeout=300,
                ) as resp:
                    async for line in resp.aiter_lines():
                        yield f"data: {line}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(stream_response(), media_type="text/event-stream")

    # Non-streaming
    async with httpx.AsyncClient() as client:
        r = await client.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json=ollama_payload,
            timeout=300,
        )
        r.raise_for_status()

    data = r.json()
    content = data.get("message", {}).get("content", "")

    # OpenAI-compatible response format
    return {
        "id": f"chatcmpl-{int(time.time())}",
        "object": "chat.completion",
        "model": req.model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": token_count,
            "completion_tokens": len(encoding.encode(content)),
            "total_tokens": token_count + len(encoding.encode(content)),
        },
    }
