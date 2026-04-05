"""
Test: Compare RAG answers — local LLM (Ollama) vs cloud LLM (OpenAI).

Metrics per question:
  - Quality:   keyword hit rate (expected keywords found in answer)
  - Speed:     response time in seconds
  - Stability: answer length consistency across runs (2 runs per question)

Requires: Ollama running with llama3.2, OPENAI_API_KEY set.
"""

import os
import sys
import time
import shutil
from dotenv import load_dotenv

from aiadvent.indexer.loader import load_directory
from aiadvent.indexer.chunker import chunk_documents
from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import ask_rag, get_llm

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs", "JMM")
INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "test_rag_compare_index")

OLLAMA_MODEL = "llama3.2"
OPENAI_MODEL = "gpt-4o-mini"
STABILITY_RUNS = 2

CONTROL_QUESTIONS = [
    {
        "question": "Что такое Java Memory Model и зачем она нужна?",
        "expected_keywords": ["JMM", "переупорядочив", "оптимизаци", "многопоточн", "модель памяти"],
    },
    {
        "question": "Что такое happens-before и какие гарантии оно даёт?",
        "expected_keywords": ["happens-before", "видимост", "порядок", "синхронизац", "действи"],
    },
    {
        "question": "В чём разница между mutex и spinlock?",
        "expected_keywords": ["мьютекс", "спинлок", "блокир", "планировщик", "ожидани"],
    },
    {
        "question": "Как работает Cache Coherence в процессоре?",
        "expected_keywords": ["кэш", "когерентност", "инвалидац", "протокол", "ядр"],
    },
    {
        "question": "Как volatile обеспечивает видимость изменений между потоками?",
        "expected_keywords": ["volatile", "happens-before", "видимост", "запис", "чтени"],
    },
]


def count_keyword_hits(text: str, keywords: list) -> int:
    text_lower = text.lower()
    return sum(1 for kw in keywords if kw.lower() in text_lower)


def check_ollama():
    try:
        import requests
        resp = requests.get("http://localhost:11434/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", [])]
        if not any(OLLAMA_MODEL in m for m in models):
            print(f"❌ Model '{OLLAMA_MODEL}' not found. Available: {models}")
            return False
        return True
    except Exception:
        print("❌ Cannot connect to Ollama. Run: ollama serve")
        return False


def timed_ask(question, store, embedder, llm, top_k=5):
    """Run ask_rag and return (result, elapsed_seconds)."""
    start = time.time()
    result = ask_rag(question, store, embedder, llm, top_k=top_k)
    elapsed = time.time() - start
    return result, elapsed


def main():
    load_dotenv()

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not set")
        sys.exit(1)

    if not check_ollama():
        sys.exit(1)

    print("🧪 Test: Local vs Cloud RAG Comparison")
    print(f"   Local:  Ollama/{OLLAMA_MODEL}")
    print(f"   Cloud:  OpenAI/{OPENAI_MODEL}")
    print(f"   Stability runs: {STABILITY_RUNS}")
    print()

    # Build index
    docs = load_directory(DOCS_DIR)
    print(f"   ✅ Loaded {len(docs)} files ({sum(len(d.text) for d in docs):,} chars)")

    chunks = chunk_documents(docs, strategy="structural")
    embedder = get_embedder("openai")
    embeddings = embedder.embed([c.text for c in chunks])

    if os.path.exists(INDEX_DIR):
        shutil.rmtree(INDEX_DIR)
    strategy_dir = os.path.join(INDEX_DIR, "structural")
    store = VectorStore()
    store.build(chunks, embeddings, embedder.name())
    store.save(strategy_dir)
    print(f"   ✅ Index: {store.size} chunks\n")

    llm_ollama = get_llm("ollama", model=OLLAMA_MODEL)
    llm_openai = get_llm("openai", model=OPENAI_MODEL)

    results = []

    for i, q in enumerate(CONTROL_QUESTIONS, 1):
        print(f"{'='*70}")
        print(f"❓ [{i}/{len(CONTROL_QUESTIONS)}] {q['question']}")
        print(f"{'='*70}")

        # Multiple runs for stability
        ollama_runs = []
        openai_runs = []

        for run in range(STABILITY_RUNS):
            r_ollama, t_ollama = timed_ask(q["question"], store, embedder, llm_ollama)
            r_openai, t_openai = timed_ask(q["question"], store, embedder, llm_openai)
            ollama_runs.append({"result": r_ollama, "time": t_ollama, "hits": count_keyword_hits(r_ollama.answer, q["expected_keywords"]), "length": len(r_ollama.answer)})
            openai_runs.append({"result": r_openai, "time": t_openai, "hits": count_keyword_hits(r_openai.answer, q["expected_keywords"]), "length": len(r_openai.answer)})

        # Averages
        ollama_avg_time = sum(r["time"] for r in ollama_runs) / STABILITY_RUNS
        openai_avg_time = sum(r["time"] for r in openai_runs) / STABILITY_RUNS
        ollama_avg_hits = sum(r["hits"] for r in ollama_runs) / STABILITY_RUNS
        openai_avg_hits = sum(r["hits"] for r in openai_runs) / STABILITY_RUNS

        # Stability: coefficient of variation of answer length
        def cv(runs):
            lengths = [r["length"] for r in runs]
            mean = sum(lengths) / len(lengths)
            if mean == 0:
                return 0.0
            variance = sum((l - mean) ** 2 for l in lengths) / len(lengths)
            return (variance ** 0.5) / mean

        ollama_cv = cv(ollama_runs)
        openai_cv = cv(openai_runs)

        print(f"\n🦙 Ollama: {ollama_avg_hits:.1f}/{len(q['expected_keywords'])} kw | {ollama_avg_time:.2f}s | stability CV={ollama_cv:.2f}")
        print(f"   {ollama_runs[0]['result'].answer}")
        print(f"\n☁️  OpenAI: {openai_avg_hits:.1f}/{len(q['expected_keywords'])} kw | {openai_avg_time:.2f}s | stability CV={openai_cv:.2f}")
        print(f"   {openai_runs[0]['result'].answer}")

        results.append({
            "question": q["question"],
            "total_kw": len(q["expected_keywords"]),
            "ollama_hits": ollama_avg_hits,
            "openai_hits": openai_avg_hits,
            "ollama_time": ollama_avg_time,
            "openai_time": openai_avg_time,
            "ollama_cv": ollama_cv,
            "openai_cv": openai_cv,
        })

    # Summary table
    print(f"\n{'='*90}")
    print(f"📋 COMPARISON: Ollama/{OLLAMA_MODEL} vs OpenAI/{OPENAI_MODEL}")
    print(f"{'='*90}")

    header = "{:<40} {:>12} {:>12} {:>10} {:>10}"
    print(header.format("", "Quality", "", "Speed(s)", ""))
    print(header.format("Question", "Ollama", "OpenAI", "Ollama", "OpenAI"))
    print("-" * 90)

    t_ollama_hits = t_openai_hits = t_kw = 0
    t_ollama_time = t_openai_time = 0.0
    t_ollama_cv = t_openai_cv = 0.0

    for r in results:
        label = r["question"]
        print(header.format(
            label,
            f"{r['ollama_hits']:.1f}/{r['total_kw']}",
            f"{r['openai_hits']:.1f}/{r['total_kw']}",
            f"{r['ollama_time']:.2f}",
            f"{r['openai_time']:.2f}",
        ))
        t_ollama_hits += r["ollama_hits"]
        t_openai_hits += r["openai_hits"]
        t_kw += r["total_kw"]
        t_ollama_time += r["ollama_time"]
        t_openai_time += r["openai_time"]
        t_ollama_cv += r["ollama_cv"]
        t_openai_cv += r["openai_cv"]

    n = len(results)
    print("-" * 90)
    print(header.format(
        "AVERAGE",
        f"{t_ollama_hits/n:.1f}/{t_kw//n}",
        f"{t_openai_hits/n:.1f}/{t_kw//n}",
        f"{t_ollama_time/n:.2f}",
        f"{t_openai_time/n:.2f}",
    ))

    # Stability summary
    print(f"\n📊 Stability (answer length CV, lower = more stable):")
    print(f"   Ollama avg CV: {t_ollama_cv/n:.3f}")
    print(f"   OpenAI avg CV: {t_openai_cv/n:.3f}")

    # Verdicts
    print(f"\n🏆 Verdicts:")
    if t_ollama_hits >= t_openai_hits:
        print(f"   Quality:   🦙 Ollama wins ({t_ollama_hits:.0f} vs {t_openai_hits:.0f} keyword hits)")
    else:
        print(f"   Quality:   ☁️  OpenAI wins ({t_openai_hits:.0f} vs {t_ollama_hits:.0f} keyword hits)")

    if t_ollama_time <= t_openai_time:
        print(f"   Speed:     🦙 Ollama wins ({t_ollama_time/n:.2f}s vs {t_openai_time/n:.2f}s avg)")
    else:
        print(f"   Speed:     ☁️  OpenAI wins ({t_openai_time/n:.2f}s vs {t_ollama_time/n:.2f}s avg)")

    if t_ollama_cv <= t_openai_cv:
        print(f"   Stability: 🦙 Ollama wins (CV {t_ollama_cv/n:.3f} vs {t_openai_cv/n:.3f})")
    else:
        print(f"   Stability: ☁️  OpenAI wins (CV {t_openai_cv/n:.3f} vs {t_ollama_cv/n:.3f})")

    print(f"\n✅ Comparison test complete!")


if __name__ == "__main__":
    main()
