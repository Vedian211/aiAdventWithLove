import os

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
API_KEY = os.getenv("LLM_API_KEY", "change-me-in-production")
RATE_LIMIT = os.getenv("RATE_LIMIT", "10/minute")
MAX_CONTEXT_TOKENS = int(os.getenv("MAX_CONTEXT_TOKENS", "8192"))
