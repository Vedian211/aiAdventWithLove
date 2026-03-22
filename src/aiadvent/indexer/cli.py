"""CLI for document indexing pipeline."""

import argparse
import os
import sys

from .loader import load_directory
from .chunker import chunk_documents
from .embedder import get_embedder
from .store import VectorStore
from .rag import ask_rag, ask_no_rag, get_llm
from .reranker import get_reranker

DEFAULT_INDEX_DIR = os.path.join("data", "index")


def cmd_build(args):
    print(f"📂 Loading documents from: {args.source}")
    docs = load_directory(args.source)
    if not docs:
        print("❌ No documents found.")
        return

    total_chars = sum(len(d.text) for d in docs)
    print(f"   ✅ Loaded {len(docs)} files ({total_chars:,} chars)")

    print(f"✂️  Chunking with strategy: {args.strategy}")
    kwargs = {}
    if args.strategy == "fixed":
        kwargs = {"chunk_size": args.chunk_size, "overlap": args.overlap}
    chunks = chunk_documents(docs, strategy=args.strategy, **kwargs)
    print(f"   ✅ {len(chunks)} chunks created")

    print(f"🧠 Generating embeddings with: {args.embedder}")
    embedder = get_embedder(args.embedder, model=args.model) if args.model else get_embedder(args.embedder)
    texts = [c.text for c in chunks]
    embeddings = embedder.embed(texts)
    print(f"   ✅ {len(embeddings)} embeddings ({embedder.dimension()}d)")

    index_dir = os.path.join(args.index_dir, args.strategy)
    store = VectorStore()
    store.build(chunks, embeddings, embedder.name())
    store.save(index_dir)
    print(f"💾 Index saved to: {index_dir} ({store.size} chunks)")


def cmd_search(args):
    index_dir = os.path.join(args.index_dir, args.strategy)
    store = VectorStore()
    store.load(index_dir)
    print(f"🔍 Searching index ({store.size} chunks, embedder: {store.embedder_name})")

    embedder = get_embedder(args.embedder)
    query_vec = embedder.embed([args.query])[0]
    results = store.search(query_vec, top_k=args.top_k)

    for i, (chunk, dist) in enumerate(results, 1):
        meta = chunk["metadata"]
        print(f"\n--- Result {i} (distance: {dist:.4f}) ---")
        print(f"📄 {meta.get('title', '?')} | section: {meta.get('section', 'N/A')}")
        preview = chunk["text"][:300].replace("\n", " ")
        print(f"   {preview}...")


def cmd_compare(args):
    print(f"📂 Loading documents from: {args.source}")
    docs = load_directory(args.source)
    if not docs:
        print("❌ No documents found.")
        return

    total_chars = sum(len(d.text) for d in docs)
    print(f"   ✅ Loaded {len(docs)} files ({total_chars:,} chars)\n")

    for strategy in ("fixed", "structural"):
        kwargs = {"chunk_size": args.chunk_size, "overlap": args.overlap} if strategy == "fixed" else {}
        chunks = chunk_documents(docs, strategy=strategy, **kwargs)
        sizes = [c.metadata["char_count"] for c in chunks]

        print(f"📊 Strategy: {strategy}")
        print(f"   Chunks:    {len(chunks)}")
        print(f"   Avg size:  {sum(sizes) // len(sizes)} chars")
        print(f"   Min size:  {min(sizes)} chars")
        print(f"   Max size:  {max(sizes)} chars")
        print()


def cmd_ask(args):
    llm = get_llm(args.llm, model=args.llm_model) if args.llm_model else get_llm(args.llm)

    if args.mode in ("rag", "compare", "full_compare"):
        index_dir = os.path.join(args.index_dir, args.strategy)
        store = VectorStore()
        store.load(index_dir)
        embedder = get_embedder(args.embedder)

    # full_compare: run all modes on one question
    if args.mode == "full_compare":
        _run_full_compare(args.query, store, embedder, llm, args)
        return

    reranker = None
    if args.rerank != "none" and args.mode in ("rag", "compare"):
        reranker = get_reranker(args.rerank, top_k=args.top_k, threshold=args.threshold, llm=llm)

    if args.mode in ("rag", "compare"):
        result = ask_rag(
            args.query, store, embedder, llm,
            top_k=args.top_k,
            reranker=reranker,
            top_k_initial=args.top_k_initial,
            use_rewrite=args.rewrite,
        )
        label = f"RAG"
        if reranker:
            label += f" + {reranker.name()}"
        if args.rewrite:
            label += " + rewrite"
        print(f"🤖 {label} (LLM: {llm.name()}):\n")
        if not result.confident:
            print(f"⚠️  Низкая релевантность контекста\n")
        if result.rewritten_query:
            print(f"🔄 Rewritten query: {result.rewritten_query}\n")
        print(result.answer)
        if result.quotes:
            print(f"\n💬 Цитаты:")
            for q in result.quotes:
                print(f"   > \"{q['text']}\"")
                print(f"     — {q.get('source', '?')}")
        print(f"\n📚 Источники:")
        for s in result.sources:
            print(f"   [{s['distance']:.4f}] {s['source']}")

    if args.mode == "compare":
        print(f"\n{'='*60}\n")

    if args.mode in ("no_rag", "compare"):
        result_no = ask_no_rag(args.query, llm)
        print(f"🤖 Ответ без RAG (LLM: {llm.name()}):\n")
        print(result_no.answer)


def _run_full_compare(query, store, embedder, llm, args):
    """Run all RAG modes on a single question and print comparison."""
    modes = [
        ("Baseline (no filter)", None, False),
        ("Threshold filter", "threshold", False),
        ("Heuristic reranker", "heuristic", False),
        ("Cross-encoder reranker", "cross_encoder", False),
        ("Query rewrite only", None, True),
        ("Full (rewrite + heuristic)", "heuristic", True),
    ]

    print(f"❓ Query: {query}\n")
    print(f"{'='*70}")

    for label, rerank_strategy, use_rewrite in modes:
        reranker = None
        if rerank_strategy:
            reranker = get_reranker(rerank_strategy, top_k=args.top_k, threshold=args.threshold, llm=llm)

        result = ask_rag(
            query, store, embedder, llm,
            top_k=args.top_k,
            reranker=reranker,
            top_k_initial=args.top_k_initial,
            use_rewrite=use_rewrite,
        )

        print(f"\n🤖 [{label}]")
        if result.rewritten_query:
            print(f"   🔄 Rewritten: {result.rewritten_query}")
        print(f"   📚 Sources ({len(result.sources)}):")
        for s in result.sources:
            print(f"      [{s['distance']:.4f}] {s['source']}")
        print(f"   Answer: {result.answer[:200]}...")
        print(f"{'='*70}")

    # No-RAG baseline
    result_no = ask_no_rag(query, llm)
    print(f"\n🤖 [No-RAG baseline]")
    print(f"   Answer: {result_no.answer[:200]}...")


def main():
    parser = argparse.ArgumentParser(description="Document indexer")
    sub = parser.add_subparsers(dest="command")

    # build
    b = sub.add_parser("build", help="Build index from documents")
    b.add_argument("--source", required=True, help="Directory with documents")
    b.add_argument("--strategy", choices=["fixed", "structural"], default="fixed")
    b.add_argument("--embedder", choices=["openai", "ollama"], default="openai")
    b.add_argument("--model", default=None, help="Embedding model name")
    b.add_argument("--chunk-size", type=int, default=1000)
    b.add_argument("--overlap", type=int, default=200)
    b.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)

    # search
    s = sub.add_parser("search", help="Search the index")
    s.add_argument("query", help="Search query")
    s.add_argument("--top-k", type=int, default=5)
    s.add_argument("--strategy", choices=["fixed", "structural"], default="fixed")
    s.add_argument("--embedder", choices=["openai", "ollama"], default="openai")
    s.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)

    # compare chunking
    c = sub.add_parser("compare", help="Compare chunking strategies")
    c.add_argument("--source", required=True, help="Directory with documents")
    c.add_argument("--chunk-size", type=int, default=1000)
    c.add_argument("--overlap", type=int, default=200)

    # ask
    a = sub.add_parser("ask", help="Ask a question (RAG / no-RAG / compare / full_compare)")
    a.add_argument("query", help="Question to ask")
    a.add_argument("--mode", choices=["rag", "no_rag", "compare", "full_compare"], default="compare")
    a.add_argument("--strategy", choices=["fixed", "structural"], default="fixed")
    a.add_argument("--embedder", choices=["openai", "ollama"], default="openai")
    a.add_argument("--llm", choices=["openai", "ollama"], default="openai")
    a.add_argument("--llm-model", default=None, help="LLM model name")
    a.add_argument("--top-k", type=int, default=5)
    a.add_argument("--top-k-initial", type=int, default=None, help="Top-K before reranking (default: top_k * 3)")
    a.add_argument("--rerank", choices=["none", "threshold", "heuristic", "cross_encoder"], default="none")
    a.add_argument("--rewrite", action="store_true", help="Enable query rewriting")
    a.add_argument("--threshold", type=float, default=1.0, help="Distance threshold for filtering")
    a.add_argument("--index-dir", default=DEFAULT_INDEX_DIR)

    args = parser.parse_args()

    if args.command == "build":
        cmd_build(args)
    elif args.command == "search":
        cmd_search(args)
    elif args.command == "compare":
        cmd_compare(args)
    elif args.command == "ask":
        cmd_ask(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
