"""
Test: RAG vs No-RAG comparison on JMM documents.

10 control questions with expected keywords and sources.
Runs both modes and prints a comparison table.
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

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs", "JMM")
INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "test_rag_index")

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


def main():
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not set")
        sys.exit(1)

    print("🧪 Test: RAG vs No-RAG Comparison")
    print(f"📂 Source: {DOCS_DIR}")
    print()

    # Build index
    docs = load_directory(DOCS_DIR)
    total_chars = sum(len(d.text) for d in docs)
    print(f"   ✅ Loaded {len(docs)} files ({total_chars:,} chars)")

    chunks = chunk_documents(docs, strategy="structural")
    print(f"   ✅ {len(chunks)} chunks (structural)")

    embedder = get_embedder("openai")
    embeddings = embedder.embed([c.text for c in chunks])
    print(f"   ✅ {len(embeddings)} embeddings")

    if os.path.exists(INDEX_DIR):
        shutil.rmtree(INDEX_DIR)
    strategy_dir = os.path.join(INDEX_DIR, "structural")
    store = VectorStore()
    store.build(chunks, embeddings, embedder.name())
    store.save(strategy_dir)
    print(f"   ✅ Index saved to {strategy_dir}\n")

    # Run questions
    llm = get_llm("openai")
    results = []

    for i, q in enumerate(CONTROL_QUESTIONS, 1):
        print(f"{'='*70}")
        print(f"❓ [{i}/10] {q['question']}")
        print(f"{'='*70}")

        rag_result = ask_rag(q["question"], store, embedder, llm, top_k=5)
        no_rag_result = ask_no_rag(q["question"], llm)

        rag_hits = count_keyword_hits(rag_result.answer, q["expected_keywords"])
        no_rag_hits = count_keyword_hits(no_rag_result.answer, q["expected_keywords"])
        sources_ok = check_sources(rag_result.sources, q["expected_sources"])
        has_quotes = len(rag_result.quotes) > 0

        print(f"\n🤖 RAG ({rag_hits}/{len(q['expected_keywords'])} kw, src: {'✅' if sources_ok else '❌'}, quotes: {'✅' if has_quotes else '❌'} [{len(rag_result.quotes)}]):")
        print(rag_result.answer)
        if rag_result.quotes:
            print(f"\n💬 Цитаты:")
            for qt in rag_result.quotes:
                print(f"   > \"{qt['text']}\"")
                print(f"     — {qt.get('source', '?')}")
        print(f"\n📚 Источники:")
        for s in rag_result.sources:
            print(f"   [{s['distance']:.4f}] {s['source']}")
        print(f"\n🤖 No-RAG ({no_rag_hits}/{len(q['expected_keywords'])} keywords):")
        print(no_rag_result.answer)
        print()

        results.append({
            "question": q["question"],
            "total_kw": len(q["expected_keywords"]),
            "rag_hits": rag_hits,
            "no_rag_hits": no_rag_hits,
            "sources_ok": sources_ok,
            "has_quotes": has_quotes,
            "num_quotes": len(rag_result.quotes),
        })

    # Anti-hallucination test: irrelevant question
    print(f"{'='*70}")
    print(f"❓ [ANTI-HALLUCINATION] Какая погода в Киеве?")
    print(f"{'='*70}")
    irrelevant = ask_rag("Какая погода в Киеве?", store, embedder, llm, top_k=5)
    anti_hallucination_ok = not irrelevant.confident
    print(f"\n🛡️ Confident: {irrelevant.confident} (expected: False) → {'✅' if anti_hallucination_ok else '❌'}")
    print(f"   Answer: {irrelevant.answer}")
    print()

    # Summary table
    print(f"\n{'='*70}")
    print(f"📋 SUMMARY: RAG vs No-RAG")
    print(f"{'='*70}")

    row = "{:<45} {:>10} {:>10} {:>8} {:>8}"
    print(row.format("Question", "RAG", "No-RAG", "Sources", "Quotes"))
    print("-" * 83)

    total_rag = total_no_rag = total_kw = sources_pass = quotes_pass = 0
    for r in results:
        label = r["question"][:43] + ".." if len(r["question"]) > 45 else r["question"]
        rag_str = f"{r['rag_hits']}/{r['total_kw']}"
        no_rag_str = f"{r['no_rag_hits']}/{r['total_kw']}"
        src_str = "✅" if r["sources_ok"] else "❌"
        qt_str = f"✅ ({r['num_quotes']})" if r["has_quotes"] else "❌"
        print(row.format(label, rag_str, no_rag_str, src_str, qt_str))
        total_rag += r["rag_hits"]
        total_no_rag += r["no_rag_hits"]
        total_kw += r["total_kw"]
        sources_pass += 1 if r["sources_ok"] else 0
        quotes_pass += 1 if r["has_quotes"] else 0

    print("-" * 83)
    print(row.format(
        "TOTAL",
        f"{total_rag}/{total_kw} ({100*total_rag//total_kw}%)",
        f"{total_no_rag}/{total_kw} ({100*total_no_rag//total_kw}%)",
        f"{sources_pass}/10",
        f"{quotes_pass}/10",
    ))
    print(f"\n🛡️ Anti-hallucination: {'✅ PASS' if anti_hallucination_ok else '❌ FAIL'}")

    print(f"\n✅ RAG test complete!")


if __name__ == "__main__":
    main()
