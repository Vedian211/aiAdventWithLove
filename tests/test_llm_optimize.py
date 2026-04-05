"""
Test: Optimize local LLM for Java concurrency code review.

Task: Given Java code with known concurrency bugs, the model must return
structured JSON with found issues.

Compares:
  - Baseline (defaults + simple prompt) vs optimized (tuned params + few-shot prompt)
  - Temperature sweep: 0.0, 0.3, 0.7, 1.0
  - Max tokens sweep: 256, 512, 1024
  - Prompt: simple vs detailed few-shot
  - Speed and resource consumption

Requires: Ollama running with llama3.2 pulled.
"""

import json
import os
import re
import sys
import time

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

OLLAMA_MODEL = "llama3.2"
OLLAMA_BASE_URL = "http://localhost:11434"

# ── Test cases: Java code with known concurrency bugs ──

TEST_CASES = [
    {
        "name": "Missing volatile",
        "code": """
public class StopFlag {
    private boolean running = true;

    public void stop() {
        running = false;
    }

    public void run() {
        while (running) {
            // do work
        }
    }
}""",
        "expected_issues": ["volatile", "visibility"],
    },
    {
        "name": "Check-then-act race",
        "code": """
public class LazyInit {
    private static LazyInit instance;

    public static LazyInit getInstance() {
        if (instance == null) {
            instance = new LazyInit();
        }
        return instance;
    }
}""",
        "expected_issues": ["race", "synchroniz"],
    },
    {
        "name": "Non-atomic compound operation",
        "code": """
public class Counter {
    private int count = 0;

    public void increment() {
        count++;
    }

    public int getCount() {
        return count;
    }
}""",
        "expected_issues": ["atomic", "race", "synchroniz"],
    },
    {
        "name": "Double-checked locking broken",
        "code": """
public class Singleton {
    private static Singleton instance;

    public static Singleton getInstance() {
        if (instance == null) {
            synchronized (Singleton.class) {
                if (instance == null) {
                    instance = new Singleton();
                }
            }
        }
        return instance;
    }
}""",
        "expected_issues": ["volatile", "reorder"],
    },
    {
        "name": "Shared mutable list without sync",
        "code": """
import java.util.ArrayList;
import java.util.List;

public class EventLog {
    private final List<String> events = new ArrayList<>();

    public void addEvent(String event) {
        events.add(event);
    }

    public List<String> getEvents() {
        return events;
    }
}""",
        "expected_issues": ["thread-safe", "synchroniz", "concurrent"],
    },
]

# ── Prompts ──

SIMPLE_PROMPT = """Review this Java code for concurrency issues.
Reply with ONLY a JSON object, no explanation, no code fixes, no markdown.

Format: {{"issues": [{{"line": <number>, "type": "<type>", "description": "<one sentence>"}}]}}

{code}"""

FEWSHOT_PROMPT = """You are a Java concurrency bug detector. Output ONLY valid JSON, nothing else.

Format: {{"issues": [{{"line": <number>, "type": "<issue_type>", "description": "<brief explanation>"}}]}}

Issue types: data_race, missing_volatile, missing_sync, non_atomic, unsafe_publication

Example:
Input:
private boolean done = false;
public void finish() {{ done = true; }}
public void waitDone() {{ while (!done) {{}} }}

Output:
{{"issues": [{{"line": 1, "type": "missing_volatile", "description": "Field done is read/written from multiple threads without volatile"}}]}}

Input:
{code}

Output:"""


def check_ollama():
    try:
        import requests
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", [])]
        if not any(OLLAMA_MODEL in m for m in models):
            print(f"❌ Model '{OLLAMA_MODEL}' not found. Available: {models}")
            return False
        return True
    except Exception:
        print("❌ Cannot connect to Ollama. Run: ollama serve")
        return False


def call_ollama(prompt: str, temperature: float = None, max_tokens: int = None) -> tuple:
    """Call Ollama and return (response_text, elapsed_seconds)."""
    import requests
    options = {}
    if temperature is not None:
        options["temperature"] = temperature
    if max_tokens is not None:
        options["num_predict"] = max_tokens

    start = time.time()
    resp = requests.post(
        f"{OLLAMA_BASE_URL}/api/generate",
        json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False, "options": options},
        timeout=120,
    )
    elapsed = time.time() - start
    resp.raise_for_status()
    return resp.json()["response"], elapsed


def parse_json_response(text: str) -> dict:
    """Try to extract JSON with 'issues' key from model response."""
    # Find all JSON-like objects
    for match in re.finditer(r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', text):
        try:
            parsed = json.loads(match.group())
            if "issues" in parsed:
                return parsed
        except json.JSONDecodeError:
            continue
    # Fallback: try the whole response
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        return None


def score_response(parsed: dict, expected_keywords: list) -> dict:
    """Score a parsed response against expected issues."""
    if parsed is None:
        return {"valid_json": False, "issues_found": 0, "keyword_hits": 0, "total_keywords": len(expected_keywords)}

    issues = parsed.get("issues", [])
    all_text = json.dumps(parsed).lower()
    hits = sum(1 for kw in expected_keywords if kw.lower() in all_text)

    return {
        "valid_json": True,
        "issues_found": len(issues),
        "keyword_hits": hits,
        "total_keywords": len(expected_keywords),
    }


def run_config(label: str, prompt_template: str, temperature: float = None, max_tokens: int = None) -> list:
    """Run all test cases with given config. Returns list of result dicts."""
    print(f"\n{'='*70}")
    print(f"⚙️  Config: {label}")
    params = []
    if temperature is not None:
        params.append(f"temperature={temperature}")
    if max_tokens is not None:
        params.append(f"max_tokens={max_tokens}")
    print(f"   Params: {', '.join(params) if params else 'defaults'}")
    print(f"{'='*70}")

    results = []
    for tc in TEST_CASES:
        prompt = prompt_template.format(code=tc["code"])
        response, elapsed = call_ollama(prompt, temperature=temperature, max_tokens=max_tokens)
        parsed = parse_json_response(response)
        sc = score_response(parsed, tc["expected_issues"])

        status = "✅" if sc["valid_json"] and sc["keyword_hits"] > 0 else "❌"
        print(f"\n   {status} {tc['name']}: JSON={'✅' if sc['valid_json'] else '❌'} | "
              f"issues={sc['issues_found']} | keywords={sc['keyword_hits']}/{sc['total_keywords']} | {elapsed:.2f}s")
        print(f"      Response: {response}")

        results.append({
            "name": tc["name"],
            "elapsed": elapsed,
            "valid_json": sc["valid_json"],
            "issues_found": sc["issues_found"],
            "keyword_hits": sc["keyword_hits"],
            "total_keywords": sc["total_keywords"],
        })

    return results


def summarize(label: str, results: list) -> dict:
    """Compute aggregate metrics for a config run."""
    n = len(results)
    return {
        "label": label,
        "json_rate": sum(1 for r in results if r["valid_json"]) / n,
        "avg_issues": sum(r["issues_found"] for r in results) / n,
        "keyword_rate": sum(r["keyword_hits"] for r in results) / sum(r["total_keywords"] for r in results),
        "avg_time": sum(r["elapsed"] for r in results) / n,
        "total_time": sum(r["elapsed"] for r in results),
    }


def main():
    if not check_ollama():
        sys.exit(1)

    print("🧪 Test: Local LLM Optimization for Java Concurrency Review")
    print(f"   Model: {OLLAMA_MODEL}")
    print(f"   Test cases: {len(TEST_CASES)}")

    all_summaries = []

    # ── 1. Baseline ──
    results = run_config("BASELINE (defaults + simple prompt)", SIMPLE_PROMPT)
    all_summaries.append(summarize("Baseline", results))

    # ── 2. Temperature sweep ──
    for temp in [0.0, 0.3, 0.7, 1.0]:
        results = run_config(f"Temperature={temp} + simple prompt", SIMPLE_PROMPT, temperature=temp)
        all_summaries.append(summarize(f"temp={temp}", results))

    # ── 3. Max tokens sweep (with best-guess temperature=0.0) ──
    for mt in [256, 512, 1024]:
        results = run_config(f"max_tokens={mt}, temp=0.0 + simple prompt", SIMPLE_PROMPT, temperature=0.0, max_tokens=mt)
        all_summaries.append(summarize(f"max_tok={mt}", results))

    # ── 4. Few-shot prompt (temp=0.0) ──
    results = run_config("Few-shot prompt, temp=0.0", FEWSHOT_PROMPT, temperature=0.0)
    all_summaries.append(summarize("Few-shot", results))

    # ── 5. Optimized: few-shot + temp=0.0 + max_tokens=512 ──
    results = run_config("OPTIMIZED (few-shot + temp=0.0 + max_tokens=512)", FEWSHOT_PROMPT, temperature=0.0, max_tokens=512)
    all_summaries.append(summarize("Optimized", results))

    # ── Summary table ──
    print(f"\n{'='*90}")
    print(f"📋 OPTIMIZATION RESULTS")
    print(f"{'='*90}")

    header = "{:<20} {:>10} {:>10} {:>12} {:>10} {:>10}"
    print(header.format("Config", "JSON %", "Avg Issues", "Keyword %", "Avg Time", "Total"))
    print("-" * 90)

    for s in all_summaries:
        print(header.format(
            s["label"],
            f"{s['json_rate']*100:.0f}%",
            f"{s['avg_issues']:.1f}",
            f"{s['keyword_rate']*100:.0f}%",
            f"{s['avg_time']:.2f}s",
            f"{s['total_time']:.1f}s",
        ))

    # ── Before vs After ──
    baseline = all_summaries[0]
    optimized = all_summaries[-1]

    print(f"\n{'='*90}")
    print(f"🏆 BEFORE vs AFTER OPTIMIZATION")
    print(f"{'='*90}")
    print(f"   {'Metric':<20} {'Baseline':>12} {'Optimized':>12} {'Change':>12}")
    print(f"   {'-'*56}")

    def delta(before, after, fmt=".0f", pct=True):
        diff = after - before
        sign = "+" if diff >= 0 else ""
        if pct:
            return f"{sign}{diff*100:{fmt}}%"
        return f"{sign}{diff:{fmt}}"

    print(f"   {'JSON valid %':<20} {baseline['json_rate']*100:>11.0f}% {optimized['json_rate']*100:>11.0f}% {delta(baseline['json_rate'], optimized['json_rate']):>12}")
    print(f"   {'Keyword hit %':<20} {baseline['keyword_rate']*100:>11.0f}% {optimized['keyword_rate']*100:>11.0f}% {delta(baseline['keyword_rate'], optimized['keyword_rate']):>12}")
    print(f"   {'Avg issues found':<20} {baseline['avg_issues']:>12.1f} {optimized['avg_issues']:>12.1f} {delta(baseline['avg_issues'], optimized['avg_issues'], '.1f', False):>12}")
    print(f"   {'Avg time (s)':<20} {baseline['avg_time']:>12.2f} {optimized['avg_time']:>12.2f} {delta(baseline['avg_time'], optimized['avg_time'], '.2f', False):>12}")

    print(f"\n✅ Optimization test complete!")


if __name__ == "__main__":
    main()
