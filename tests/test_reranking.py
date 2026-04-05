"""
Test: Compare RAG modes — baseline vs threshold vs heuristic vs cross-encoder vs rewrite vs full.

Uses 5 control questions from test_rag.py.
Builds index, runs each mode, prints comparison table.
"""

import os
import sys
import shutil
from dotenv import load_dotenv

from aiadvent.indexer.loader import load_directory
from aiadvent.indexer.chunker import chunk_documents
from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import ask_rag, ask_no_rag, get_llm
from aiadvent.indexer.reranker import get_reranker

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs", "JMM")
INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "test_rerank_index")

CONTROL_QUESTIONS = [
    {
        "question": "Что такое Java Memory Model и зачем она нужна?",
        "expected_keywords": ["JMM", "переупорядочив", "оптимизаци", "многопоточн", "модель памяти"],
        "expected_sources": ["Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "В чём разница между mutex и spinlock?",
        "expected_keywords": ["мьютекс", "спинлок", "блокир", "планировщик", "ожидани"],
        "expected_sources": ["Mutex, Semaphore, Spinlock.md"],
    },
    {
        "question": "Как работает Cache Coherence в процессоре?",
        "expected_keywords": ["кэш", "когерентност", "инвалидац", "протокол", "ядр"],
        "expected_sources": ["Cache Coherence.md"],
    },
    {
        "question": "Как volatile обеспечивает видимость изменений между потоками?",
        "expected_keywords": ["volatile", "happens-before", "видимост", "запис", "чтени"],
        "expected_sources": ["Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "Что такое Memory Barrier и зачем он нужен?",
        "expected_keywords": ["барьер", "memory barrier", "переупорядочив", "инструкц", "процессор"],
        "expected_sources": ["Memory barrier.md", "Глубокое погружение в Java Memory Model.md"],
    },
]

TOP_K = 5
TOP_K_INITIAL = 15
THRESHOLD = 1.0

MODES = [
    {"label": "No-RAG",          "reranker": None,             "rewrite": False, "is_rag": False},
    {"label": "Baseline",        "reranker": None,             "rewrite": False, "is_rag": True},
    {"label": "Threshold",       "reranker": "threshold",      "rewrite": False, "is_rag": True},
    {"label": "Heuristic",       "reranker": "heuristic",      "rewrite": False, "is_rag": True},
    {"label": "CrossEncoder",    "reranker": "cross_encoder",  "rewrite": False, "is_rag": True},
    {"label": "Rewrite",         "reranker": None,             "rewrite": True,  "is_rag": True},
    {"label": "Full",            "reranker": "heuristic",      "rewrite": True,  "is_rag": True},
]


def count_keyword_hits(text: str, keywords: list) -> int:
    text_lower = text.lower()
    return sum(1 for kw in keywords if kw.lower() in text_lower)


def check_sources(rag_sources: list, expected_files: list) -> bool:
    if not rag_sources:
        return False
    found_files = {s["source"].split(" | ")[0] for s in rag_sources}
    return any(exp in f for f in found_files for exp in expected_files)


def main():
    load_dotenv()
    if not os.getenv("OPENAI_API_KEY"):
        print("❌ OPENAI_API_KEY not set")
        sys.exit(1)

    print("🧪 Test: Reranking & Filtering Comparison")
    print(f"📂 Source: {DOCS_DIR}\n")

    # Build index
    docs = load_directory(DOCS_DIR)
    chunks = chunk_documents(docs, strategy="structural")
    embedder = get_embedder("openai")
    embeddings = embedder.embed([c.text for c in chunks])

    if os.path.exists(INDEX_DIR):
        shutil.rmtree(INDEX_DIR)
    strategy_dir = os.path.join(INDEX_DIR, "structural")
    store = VectorStore()
    store.build(chunks, embeddings, embedder.name())
    store.save(strategy_dir)
    print(f"✅ Index: {store.size} chunks\n")

    llm = get_llm("openai")

    # Collect results: mode_label -> list of {rag_hits, total_kw, sources_ok}
    all_results = {m["label"]: [] for m in MODES}

    num_q = len(CONTROL_QUESTIONS)

    for qi, q in enumerate(CONTROL_QUESTIONS, 1):
        print(f"{'='*70}")
        print(f"❓ [{qi}/{num_q}] {q['question']}")

        for mode in MODES:
            if not mode["is_rag"]:
                result = ask_no_rag(q["question"], llm)
            else:
                reranker = None
                if mode["reranker"]:
                    reranker = get_reranker(mode["reranker"], top_k=TOP_K, threshold=THRESHOLD, llm=llm)
                result = ask_rag(
                    q["question"], store, embedder, llm,
                    top_k=TOP_K,
                    reranker=reranker,
                    top_k_initial=TOP_K_INITIAL,
                    use_rewrite=mode["rewrite"],
                )

            hits = count_keyword_hits(result.answer, q["expected_keywords"])
            src_ok = check_sources(result.sources, q["expected_sources"])
            all_results[mode["label"]].append({
                "hits": hits,
                "total": len(q["expected_keywords"]),
                "sources_ok": src_ok,
            })
            tag = f"{hits}/{len(q['expected_keywords'])}"
            src_tag = "✅" if src_ok else ("—" if not mode["is_rag"] else "❌")
            rw_tag = ""
            if result.rewritten_query:
                rw_tag = f"\n{'':19s}🔄 Rewrite: {result.rewritten_query}"
            print(f"   {mode['label']:15s} kw={tag} src={src_tag}{rw_tag}")

    # Summary table
    print(f"\n{'='*70}")
    print(f"📋 SUMMARY TABLE")
    print(f"{'='*70}")

    header = f"{'Mode':15s} {'Keywords':>12s} {'Sources':>10s}"
    print(header)
    print("-" * 40)

    for mode in MODES:
        data = all_results[mode["label"]]
        total_hits = sum(d["hits"] for d in data)
        total_kw = sum(d["total"] for d in data)
        src_pass = sum(1 for d in data if d["sources_ok"])
        pct = 100 * total_hits // total_kw if total_kw else 0
        src_str = f"{src_pass}/{num_q}" if mode["is_rag"] else "—"
        print(f"{mode['label']:15s} {total_hits:>3d}/{total_kw} ({pct:2d}%) {src_str:>10s}")

    print(f"\n✅ Reranking comparison complete!")


if __name__ == "__main__":
    main()
