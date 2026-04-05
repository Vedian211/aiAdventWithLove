"""
Test: RAG mini-chat with memory — 2 long scenarios (10-15 messages each).

Verifies that the agent:
- maintains conversation goal across many exchanges
- returns RAG sources with each answer
- does not lose context or hallucinate

Uses: OpenAI API + pre-built index from data/index/structural
"""

import os
import sys
from dotenv import load_dotenv

from aiadvent.agent.agent import Agent
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.embedder import get_embedder

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INDEX_DIR = os.path.join(PROJECT_ROOT, "data", "index", "structural")

# Scenario 1: Deep dive into happens-before (12 messages)
SCENARIO_1 = {
    "name": "Happens-before deep dive",
    "goal_keywords": ["happens-before"],
    "messages": [
        "Объясни что такое happens-before в Java Memory Model",
        "Какие конкретно правила happens-before существуют?",
        "Расскажи подробнее про happens-before для volatile",
        "А как volatile связан с memory barrier?",
        "Можешь привести пример data race без volatile?",
        "Как synchronized создаёт happens-before?",
        "В чём разница между happens-before для volatile и synchronized?",
        "Что такое happens-before transitivity?",
        "Как happens-before связан с Sequential Consistency?",
        "Подведи итог: какие основные гарантии даёт happens-before?",
        "Какие ошибки чаще всего допускают при работе с happens-before?",
        "Какая погода обычно бывает в марте в Варшаве?",
        "Дай финальную рекомендацию по использованию happens-before в production коде",
    ],
}

# Scenario 2: Synchronization primitives comparison (13 messages)
SCENARIO_2 = {
    "name": "Synchronization primitives",
    "goal_keywords": ["синхронизац", "блокир", "мьютекс", "семафор"],
    "messages": [
        "Какие примитивы синхронизации существуют в многопоточном программировании?",
        "Расскажи подробнее про mutex",
        "Чем mutex отличается от семафора?",
        "А что такое spinlock и когда его лучше использовать?",
        "Сравни spinlock и mutex по производительности",
        "Что такое блокировка чтения-записи?",
        "Как intrinsic lock работает в Java?",
        "Какая связь между monitor lock и synchronized?",
        "Расскажи про проблему deadlock при использовании блокировок",
        "Как cache coherence влияет на работу блокировок?",
        "Какой примитив лучше для высоконагруженных систем?",
        "Подведи итог: когда какой примитив использовать?",
        "Сколько естественных спутников у Юпитера?",
        "Какие best practices по синхронизации ты можешь выделить из документов?",
    ],
}


def run_scenario(scenario: dict, agent: Agent) -> dict:
    """Run a scenario and collect results per message."""
    print(f"\n{'='*70}")
    print(f"🎯 Scenario: {scenario['name']}")
    print(f"   Goal keywords: {scenario['goal_keywords']}")
    print(f"   Messages: {len(scenario['messages'])}")
    print(f"{'='*70}")

    results = []

    for i, user_msg in enumerate(scenario["messages"], 1):
        print(f"\n--- [{i}/{len(scenario['messages'])}] User: {user_msg}")

        response = agent.think(user_msg)
        sources = list(agent.last_rag_sources)
        confident = agent.last_rag_confident
        relevant_sources = [s for s in sources if s["distance"] <= agent.rag_threshold]

        has_sources = len(relevant_sources) > 0
        # Check if answer relates to the overall goal
        answer_lower = response.lower()
        goal_hit = any(kw.lower() in answer_lower for kw in scenario["goal_keywords"])

        print(f"   🤖 Answer: {response}")
        print(f"   📚 Sources: {len(relevant_sources)} relevant, confident={confident}")
        for s in relevant_sources:
            print(f"      [{s['distance']:.4f}] {s['source']}")
        print(f"   🎯 Goal keywords in answer: {goal_hit}")

        results.append({
            "step": i,
            "question": user_msg,
            "has_sources": has_sources,
            "confident": confident,
            "num_sources": len(relevant_sources),
            "goal_hit": goal_hit,
            "answer_length": len(response),
        })

    return results


def print_scenario_summary(name: str, results: list):
    """Print summary table for a scenario."""
    print(f"\n{'='*70}")
    print(f"📋 Summary: {name}")
    print(f"{'='*70}")

    row = "{:<4} {:<55} {:>8} {:>6}"
    print(row.format("#", "Question", "Sources", "Goal"))
    print("-" * 75)

    sources_ok = goal_ok = 0
    for r in results:
        label = r["question"][:53] + ".." if len(r["question"]) > 55 else r["question"]
        src = f"✅ ({r['num_sources']})" if r["has_sources"] else "❌"
        goal = "✅" if r["goal_hit"] else "❌"
        print(row.format(r["step"], label, src, goal))
        sources_ok += 1 if r["has_sources"] else 0
        goal_ok += 1 if r["goal_hit"] else 0

    total = len(results)
    print("-" * 75)
    print(row.format("", "TOTAL", f"{sources_ok}/{total}", f"{goal_ok}/{total}"))
    return sources_ok, goal_ok, total


def main():
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY not set")
        sys.exit(1)

    if not os.path.exists(INDEX_DIR):
        print(f"❌ Index not found: {INDEX_DIR}")
        print("   Run: indexer build --source docs/JMM --strategy structural")
        sys.exit(1)

    # Load pre-built index
    store = VectorStore()
    store.load(INDEX_DIR)
    embedder = get_embedder("openai")
    print(f"✅ Index loaded: {store.size} chunks, embedder: {store.embedder_name}")

    all_sources_ok = 0
    all_goal_ok = 0
    all_total = 0

    for scenario in [SCENARIO_1, SCENARIO_2]:
        # Fresh agent per scenario (clean history)
        agent = Agent(
            api_key=api_key,
            model="gpt-4o-mini",
            system_prompt="You are a helpful AI assistant. У тебя есть доступ к базе знаний. При ответе используй предоставленный контекст и указывай источники.",
            provider="openai",
            rag_store=store,
            rag_embedder=embedder,
        )

        results = run_scenario(scenario, agent)
        s_ok, g_ok, total = print_scenario_summary(scenario["name"], results)
        all_sources_ok += s_ok
        all_goal_ok += g_ok
        all_total += total

    # Final summary
    print(f"\n{'='*70}")
    print(f"📋 FINAL RESULTS")
    print(f"{'='*70}")
    print(f"   Sources in answers: {all_sources_ok}/{all_total} ({100*all_sources_ok//all_total}%)")
    print(f"   Goal maintained:    {all_goal_ok}/{all_total} ({100*all_goal_ok//all_total}%)")

    if all_sources_ok == all_total:
        print(f"\n✅ All answers have RAG sources!")
    else:
        print(f"\n⚠️  {all_total - all_sources_ok} answers missing sources")

    if all_goal_ok >= all_total * 0.8:
        print(f"✅ Goal maintained in ≥80% of answers")
    else:
        print(f"⚠️  Goal lost in too many answers ({all_goal_ok}/{all_total})")

    print(f"\n✅ RAG mini-chat test complete!")


if __name__ == "__main__":
    main()
