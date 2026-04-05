"""
Test: Document Indexing Pipeline

Full pipeline for both strategies (fixed, structural):
  load → chunk → embed → save index → search

Ends with a comparison table of the two strategies.
"""

import os
import sys
import shutil
from dotenv import load_dotenv

from aiadvent.indexer.loader import load_directory
from aiadvent.indexer.chunker import chunk_documents
from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs", "JMM")
INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "test_index")
TEST_QUERIES = [
    "Что такое Java Memory Model и зачем она нужна?",
    "Как работает happens-before и какие гарантии даёт?",
    "В чём разница между mutex, semaphore и spinlock?",
    "Что такое Cache Coherence и как он обеспечивает консистентность?",
    "Как volatile обеспечивает видимость изменений между потоками?",
]


def run_pipeline(docs, strategy, embedder, index_dir, **chunk_kwargs):
    """Run full indexing pipeline for one strategy. Returns stats dict."""
    print(f"\n{'='*60}")
    print(f"📊 Strategy: {strategy.upper()}")
    print(f"{'='*60}")

    # 1. Chunk
    chunks = chunk_documents(docs, strategy=strategy, **chunk_kwargs)
    sizes = [c.metadata["char_count"] for c in chunks]
    print(f"✂️  Chunks: {len(chunks)}")
    print(f"   Avg size: {sum(sizes)//len(sizes)} chars")
    print(f"   Min size: {min(sizes)} chars")
    print(f"   Max size: {max(sizes)} chars")

    # 2. Embed
    print(f"🧠 Generating embeddings...")
    texts = [c.text for c in chunks]
    embeddings = embedder.embed(texts)
    print(f"   ✅ {len(embeddings)} embeddings ({embedder.dimension()}d)")

    # 3. Save index
    strategy_dir = os.path.join(index_dir, strategy)
    store = VectorStore()
    store.build(chunks, embeddings, embedder.name())
    store.save(strategy_dir)
    print(f"💾 Index saved to: {strategy_dir}")

    # 4. Search
    print(f"🔍 Search results:")
    search_results = {}
    for query in TEST_QUERIES:
        query_vec = embedder.embed([query])[0]
        results = store.search(query_vec, top_k=3)
        search_results[query] = results
        print(f"\n   Q: \"{query}\"")
        for i, (chunk, dist) in enumerate(results, 1):
            meta = chunk["metadata"]
            title = meta.get("title", "?")
            section = meta.get("section", "N/A")
            preview = chunk["text"][:120].replace("\n", " ").strip()
            print(f"   {i}. [{dist:.4f}] {title} | {section}")
            print(f"      {preview}...")

    return {
        "strategy": strategy,
        "num_chunks": len(chunks),
        "avg_size": sum(sizes) // len(sizes),
        "min_size": min(sizes),
        "max_size": max(sizes),
        "search_results": search_results,
    }


def print_comparison(stats_fixed, stats_structural):
    print(f"\n{'='*60}")
    print(f"📋 COMPARISON: Fixed vs Structural")
    print(f"{'='*60}")

    row = "{:<20} {:>15} {:>15}"
    print(row.format("Metric", "Fixed", "Structural"))
    print("-" * 52)
    print(row.format("Chunks", str(stats_fixed["num_chunks"]), str(stats_structural["num_chunks"])))
    print(row.format("Avg size (chars)", str(stats_fixed["avg_size"]), str(stats_structural["avg_size"])))
    print(row.format("Min size (chars)", str(stats_fixed["min_size"]), str(stats_structural["min_size"])))
    print(row.format("Max size (chars)", str(stats_fixed["max_size"]), str(stats_structural["max_size"])))

    print(f"\n🔍 Search quality (avg distance per query, lower = better):")
    row_q = "{:<50} {:>8} {:>8}"
    print(row_q.format("Query", "Fixed", "Struct"))
    print("-" * 68)
    for query in TEST_QUERIES:
        fixed_dists = [d for _, d in stats_fixed["search_results"][query]]
        struct_dists = [d for _, d in stats_structural["search_results"][query]]
        avg_f = sum(fixed_dists) / len(fixed_dists)
        avg_s = sum(struct_dists) / len(struct_dists)
        label = query[:48] + ".." if len(query) > 50 else query
        winner = "◀" if avg_f < avg_s else "▶"
        print(row_q.format(label, f"{avg_f:.4f}", f"{avg_s:.4f}") + f"  {winner}")

    print(f"\n   ◀ = fixed wins, ▶ = structural wins")


def main():
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not set")
        sys.exit(1)

    print("🧪 Test: Document Indexing Pipeline")
    print(f"📂 Source: {os.path.abspath(DOCS_DIR)}")

    # Load documents once
    docs = load_directory(DOCS_DIR)
    if not docs:
        print("❌ No documents found")
        sys.exit(1)

    total_chars = sum(len(d.text) for d in docs)
    print(f"   ✅ Loaded {len(docs)} files ({total_chars:,} chars)")

    # Single embedder instance for both strategies
    embedder = get_embedder("openai")

    # Clean test index dir
    if os.path.exists(INDEX_DIR):
        shutil.rmtree(INDEX_DIR)

    # Run both strategies
    stats_fixed = run_pipeline(docs, "fixed", embedder, INDEX_DIR, chunk_size=1000, overlap=200)
    stats_structural = run_pipeline(docs, "structural", embedder, INDEX_DIR)

    # Comparison
    print_comparison(stats_fixed, stats_structural)

    print(f"\n{'='*60}")
    print("✅ Indexing pipeline test complete!")


if __name__ == "__main__":
    main()
