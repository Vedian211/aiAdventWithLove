"""Core review logic: diff + RAG context → LLM → structured review."""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from aiadvent.indexer.embedder import Embedder
from aiadvent.indexer.store import VectorStore
from aiadvent.indexer.rag import LLM


REVIEW_SYSTEM_PROMPT = """You are a senior code reviewer. Analyze the provided pull request diff and changed files.
You have access to project documentation and related code via RAG context.

Your review MUST include exactly these 3 sections:

### 🐛 Potential Bugs
List concrete bugs, edge cases, or errors. Reference specific lines/files. If none found, say "No issues found."

### 🏗 Architectural Issues
Identify design problems, violations of project patterns, coupling issues. Use RAG context to check consistency with existing codebase. If none found, say "No issues found."

### 💡 Recommendations
Suggest improvements: naming, types, tests, performance, readability.

Rules:
- Be specific — reference file names and line numbers from the diff
- Use RAG context to understand project conventions
- Keep it concise and actionable
- Respond in the language of code comments (default: English)"""


@dataclass
class ReviewResult:
    review_text: str
    sources: List[dict] = field(default_factory=list)


def get_pr_diff(base_branch: str = "main") -> str:
    """Get diff between base branch and HEAD."""
    result = subprocess.run(
        ["git", "diff", f"{base_branch}...HEAD"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        # Fallback: try without merge-base syntax
        result = subprocess.run(
            ["git", "diff", base_branch, "HEAD"],
            capture_output=True, text=True, timeout=30,
        )
    return result.stdout


def get_changed_files(base_branch: str = "main") -> List[str]:
    """Get list of changed file paths."""
    result = subprocess.run(
        ["git", "diff", f"{base_branch}...HEAD", "--name-only"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        result = subprocess.run(
            ["git", "diff", base_branch, "HEAD", "--name-only"],
            capture_output=True, text=True, timeout=30,
        )
    return [f for f in result.stdout.strip().split("\n") if f]


def read_changed_files(file_paths: List[str]) -> str:
    """Read content of changed files that still exist."""
    parts = []
    for fp in file_paths:
        p = Path(fp)
        if p.exists() and p.suffix in (".py", ".md", ".toml", ".yml", ".yaml", ".txt"):
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
                # Truncate very large files
                if len(text) > 5000:
                    text = text[:5000] + "\n... (truncated)"
                parts.append(f"=== {fp} ===\n{text}")
            except Exception:
                pass
    return "\n\n".join(parts)


def search_rag_context(
    diff: str,
    changed_files: List[str],
    store: VectorStore,
    embedder: Embedder,
    top_k: int = 5,
) -> tuple:
    """Search RAG index for context relevant to the changes."""
    # Build query from file names + first part of diff
    query = f"Files changed: {', '.join(changed_files)}\n{diff[:2000]}"
    query_vec = embedder.embed([query])[0]
    results = store.search(query_vec, top_k=top_k)
    relevant = [(chunk, dist) for chunk, dist in results if dist <= 1.5]

    context_parts = []
    sources = []
    for chunk, dist in relevant:
        meta = chunk["metadata"]
        source = f"{meta.get('title', '?')} | {meta.get('section', '')}"
        context_parts.append(f"[{source}]\n{chunk['text']}")
        sources.append({"source": source, "distance": dist})

    rag_text = "\n\n---\n\n".join(context_parts) if context_parts else ""
    return rag_text, sources


def review_pr(
    diff: str,
    changed_files: List[str],
    store: Optional[VectorStore],
    embedder: Optional[Embedder],
    llm: LLM,
) -> ReviewResult:
    """Run AI code review on a PR diff."""
    # Build user prompt
    parts = [f"## Diff\n```\n{diff[:15000]}\n```"]

    # Add file contents
    file_contents = read_changed_files(changed_files)
    if file_contents:
        parts.append(f"## Changed Files (full content)\n{file_contents[:10000]}")

    # Add RAG context
    sources = []
    if store and embedder and store.size > 0:
        rag_context, sources = search_rag_context(diff, changed_files, store, embedder)
        if rag_context:
            parts.append(f"## Project Context (from documentation and codebase)\n{rag_context}")

    user_prompt = "\n\n".join(parts)
    review_text = llm.generate(REVIEW_SYSTEM_PROMPT, user_prompt)

    return ReviewResult(review_text=review_text, sources=sources)
