"""
Test: RAG with Ollama (llama3.2) on JMM documents.

Uses OpenAI embeddings for retrieval, llama3.2 as LLM for answers.
Checks: keywords, sources, quotes, anti-hallucination.
Requires: Ollama running with llama3.2 pulled.
"""

import os
import sys
import shutil
from dotenv import load_dotenv

from aiadvent.indexer.loader import load_directory
from aiadvent.indexer.chunker import chunk_documents
from aiadvent.indexer.embedder import get_embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import ask_rag, get_llm

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs", "JMM")
INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "test_rag_ollama_index")

OLLAMA_MODEL = "llama3.2"

CONTROL_QUESTIONS = [
    {
        "question": "Что такое Java Memory Model и зачем она нужна?",
        "expected_keywords": ["JMM", "переупорядочив", "оптимизаци", "многопоточн", "модель памяти"],
        "expected_sources": ["Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "Что такое happens-before и какие гарантии оно даёт?",
        "expected_keywords": ["happens-before", "видимост", "порядок", "синхронизац", "действи"],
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
        "question": "Что такое Sequential Consistency?",
        "expected_keywords": ["sequential consistency", "порядок", "выполнен", "программ", "результат"],
        "expected_sources": ["Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "Как volatile обеспечивает видимость изменений между потоками?",
        "expected_keywords": ["volatile", "happens-before", "видимост", "запис", "чтени"],
        "expected_sources": ["Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "Что такое data race и как его избежать?",
        "expected_keywords": ["data race", "гонк", "синхронизац", "конфликт", "доступ"],
        "expected_sources": ["Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "Что такое Memory Barrier и зачем он нужен?",
        "expected_keywords": ["барьер", "memory barrier", "переупорядочив", "инструкц", "процессор"],
        "expected_sources": ["Memory barrier.md", "Глубокое погружение в Java Memory Model.md"],
    },
    {
        "question": "Что такое Store Buffer и как он влияет на видимость записей?",
        "expected_keywords": ["store buffer", "запис", "кэш", "видимост", "ядр"],
        "expected_sources": ["Cache Coherence.md"],
    },
    {
        "question": "Как работает семафор и чем он отличается от мьютекса?",
        "expected_keywords": ["семафор", "счётчик", "мьютекс", "блокир", "поток"],
        "expected_sources": ["Mutex, Semaphore, Spinlock.md"],
    },
]


def count_keyword_hits(text: str, keywords: list) -> int:
    text_lower = text.lower()
    return sum(1 for kw in keywords if kw.lower() in text_lower)


def check_sources(rag_sources: list, expected_files: list) -> bool:
    found_files = {s["source"].split(" | ")[0] for s in rag_sources}
    return any(exp in f for f in found_files for exp in expected_files)


def check_ollama():
    try:
        import requests
        resp = requests.get("http://localhost:11434/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", [])]
        if not any(OLLAMA_MODEL in m for m in models):
            print(f"❌ Model '{OLLAMA_MODEL}' not found. Available: {models}")
            print(f"   Run: ollama pull {OLLAMA_MODEL}")
            return False
        return True
    except Exception as e:
        print(f"❌ Cannot connect to Ollama: {e}")
        print("   Run: ollama serve")
        return False


def main():
    load_dotenv()

    if not check_ollama():
        sys.exit(1)

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not set (needed for embeddings)")
        sys.exit(1)

    print(f"🧪 Test: RAG with Ollama ({OLLAMA_MODEL})")
    print(f"📂 Source: {DOCS_DIR}")
    print()

    # Build index with OpenAI embeddings
    docs = load_directory(DOCS_DIR)
    total_chars = sum(len(d.text) for d in docs)
    print(f"   ✅ Loaded {len(docs)} files ({total_chars:,} chars)")

    chunks = chunk_documents(docs, strategy="structural")
    print(f"   ✅ {len(chunks)} chunks (structural)")

    embedder = get_embedder("openai")
    embeddings = embedder.embed([c.text for c in chunks])
    print(f"   ✅ {len(embeddings)} embeddings (OpenAI)")

    if os.path.exists(INDEX_DIR):
        shutil.rmtree(INDEX_DIR)
    strategy_dir = os.path.join(INDEX_DIR, "structural")
    store = VectorStore()
    store.build(chunks, embeddings, embedder.name())
    store.save(strategy_dir)
    print(f"   ✅ Index saved\n")

    llm = get_llm("ollama", model=OLLAMA_MODEL)
    results = []

    for i, q in enumerate(CONTROL_QUESTIONS, 1):
        print(f"{'='*70}")
        print(f"❓ [{i}/10] {q['question']}")
        print(f"{'='*70}")

        result = ask_rag(q["question"], store, embedder, llm, top_k=5)
        hits = count_keyword_hits(result.answer, q["expected_keywords"])
        sources_ok = check_sources(result.sources, q["expected_sources"])
        has_quotes = len(result.quotes) > 0

        print(f"\n🦙 Ollama/{OLLAMA_MODEL} ({hits}/{len(q['expected_keywords'])} kw, src: {'✅' if sources_ok else '❌'}, quotes: {'✅' if has_quotes else '❌'} [{len(result.quotes)}]):")
        print(result.answer)
        if result.quotes:
            print(f"\n💬 Цитаты:")
            for qt in result.quotes:
                print(f"   > \"{qt['text']}\"")
                print(f"     — {qt.get('source', '?')}")
        print(f"\n📚 Источники:")
        for s in result.sources:
            print(f"   [{s['distance']:.4f}] {s['source']}")
        print()

        results.append({
            "question": q["question"],
            "total_kw": len(q["expected_keywords"]),
            "hits": hits,
            "sources_ok": sources_ok,
            "has_quotes": has_quotes,
            "num_quotes": len(result.quotes),
        })

    # Anti-hallucination test
    print(f"{'='*70}")
    print(f"❓ [ANTI-HALLUCINATION] Какая погода в Киеве?")
    print(f"{'='*70}")
    irrelevant = ask_rag("Какая погода в Киеве?", store, embedder, llm, top_k=5)
    anti_hallucination_ok = not irrelevant.confident
    print(f"\n🛡️ Confident: {irrelevant.confident} (expected: False) → {'✅' if anti_hallucination_ok else '❌'}")
    print(f"   Answer: {irrelevant.answer}")
    print()

    # Summary
    print(f"\n{'='*70}")
    print(f"📋 SUMMARY: Ollama ({OLLAMA_MODEL}) RAG")
    print(f"{'='*70}")

    row = "{:<45} {:>10} {:>8} {:>8}"
    print(row.format("Question", "Keywords", "Sources", "Quotes"))
    print("-" * 73)

    total_hits = total_kw = sources_pass = quotes_pass = 0
    for r in results:
        label = r["question"][:43] + ".." if len(r["question"]) > 45 else r["question"]
        qt_str = f"✅ ({r['num_quotes']})" if r["has_quotes"] else "❌"
        print(row.format(label, f"{r['hits']}/{r['total_kw']}", "✅" if r["sources_ok"] else "❌", qt_str))
        total_hits += r["hits"]
        total_kw += r["total_kw"]
        sources_pass += 1 if r["sources_ok"] else 0
        quotes_pass += 1 if r["has_quotes"] else 0

    print("-" * 73)
    print(row.format(
        "TOTAL",
        f"{total_hits}/{total_kw} ({100*total_hits//total_kw}%)",
        f"{sources_pass}/10",
        f"{quotes_pass}/10",
    ))
    print(f"\n🛡️ Anti-hallucination: {'✅ PASS' if anti_hallucination_ok else '❌ FAIL'}")

    print(f"\n✅ Ollama RAG test complete!")


if __name__ == "__main__":
    main()
