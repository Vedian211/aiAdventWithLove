"""CLI for AI code reviewer — runs locally or in CI."""

import argparse
import os
import sys
from pathlib import Path

from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import get_llm
from aiadvent.reviewer.reviewer import get_pr_diff, get_changed_files, review_pr

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _build_index(provider: str) -> tuple:
    """Build or load RAG index. Returns (store, embedder) or (None, None)."""
    from aiadvent.indexer.loader import load_directory, load_file
    from aiadvent.indexer.chunker import chunk_documents, chunk_fixed, Chunk
    from aiadvent.indexer.loader import Document

    index_dir = str(PROJECT_ROOT / "data" / "reviewer_index" / provider)
    store = VectorStore()

    # Try loading existing index
    if os.path.exists(os.path.join(index_dir, "index.faiss")):
        store.load(index_dir)
        print(f"✓ RAG index loaded: {store.size} chunks")
        return store, get_embedder(provider)

    # Build from project sources
    print("📂 Building RAG index...")
    docs = []
    for path in [PROJECT_ROOT / "README.md", PROJECT_ROOT / "pyproject.toml"]:
        if path.exists():
            doc = load_file(str(path))
            if doc:
                docs.append(doc)

    for d in [PROJECT_ROOT / "src" / "aiadvent", PROJECT_ROOT / "docs"]:
        if d.exists():
            docs.extend(load_directory(str(d)))

    if not docs:
        print("⚠️  No documents found")
        return None, None

    chunks = chunk_documents(docs, strategy="structural")
    # Split oversized chunks
    split = []
    for c in chunks:
        if len(c.text) > 4000:
            sub = chunk_fixed(Document(text=c.text, metadata=c.metadata), chunk_size=4000, overlap=200)
            split.extend(sub)
        else:
            split.append(c)
    chunks = split

    embedder = get_embedder(provider)
    embeddings = embedder.embed([c.text for c in chunks])
    store.build(chunks, embeddings, embedder.name())
    os.makedirs(index_dir, exist_ok=True)
    store.save(index_dir)
    print(f"✓ Index built: {store.size} chunks")
    return store, embedder


def run_review(base_branch: str, provider: str, model: str, output: str = None):
    """Execute the review pipeline."""
    print(f"🔍 AI Code Review: {base_branch}...HEAD | {provider}/{model}")

    # Get diff
    diff = get_pr_diff(base_branch)
    if not diff.strip():
        msg = "✅ No changes detected — nothing to review."
        print(msg)
        if output:
            Path(output).write_text(msg)
        return

    changed_files = get_changed_files(base_branch)
    print(f"   {len(changed_files)} files changed")

    # Build RAG index
    store, embedder = _build_index(provider)

    # Init LLM
    llm = get_llm(provider, model=model)

    # Run review
    print("🤖 Generating review...")
    result = review_pr(diff, changed_files, store, embedder, llm)

    # Format output
    header = "## 🤖 AI Code Review\n\n"
    body = header + result.review_text

    if result.sources:
        body += "\n\n---\n📚 **RAG Sources used:**\n"
        for s in result.sources:
            body += f"- `{s['source']}` (distance: {s['distance']:.3f})\n"

    # Output
    print("\n" + body)
    if output:
        Path(output).write_text(body, encoding="utf-8")
        print(f"\n✓ Review saved to {output}")


def main():
    parser = argparse.ArgumentParser(description="AI Code Reviewer")
    parser.add_argument("--base-branch", default="main", help="Base branch to diff against")
    parser.add_argument("--provider", default="openai", choices=["openai", "ollama"])
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--output", "-o", help="Write review to file")
    args = parser.parse_args()

    run_review(args.base_branch, args.provider, args.model, args.output)


if __name__ == "__main__":
    main()
