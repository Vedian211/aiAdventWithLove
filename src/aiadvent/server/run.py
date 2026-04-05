"""CLI entry point for the LLM gateway server."""

import uvicorn
from .config import API_KEY


def main():
    print("🚀 Starting Private LLM Gateway")
    print(f"   Ollama proxy with auth + rate limiting")
    print(f"   API Key: {API_KEY[:8]}...")
    print(f"   http://0.0.0.0:8000/health")
    print(f"   http://0.0.0.0:8000/docs")
    uvicorn.run("aiadvent.server.app:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
