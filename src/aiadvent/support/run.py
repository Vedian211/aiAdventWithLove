"""CLI entry point for the support assistant server."""

import uvicorn


def main():
    import os
    provider = os.getenv("SUPPORT_PROVIDER", "openai")
    model = os.getenv("SUPPORT_MODEL", "gpt-4o-mini" if provider == "openai" else "llama3.2")

    print("🤖 Starting Support Assistant Server")
    print(f"   Provider: {provider} | Model: {model}")
    print(f"   http://0.0.0.0:8001/support/health")
    print(f"   http://0.0.0.0:8001/docs")
    uvicorn.run("aiadvent.support.app:app", host="0.0.0.0", port=8001, reload=False)


if __name__ == "__main__":
    main()
