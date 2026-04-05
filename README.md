# AI Advent With Love

An advanced AI conversational agent with memory management, context optimization, RAG, task tracking, and automated code review capabilities.

## Architecture Overview

```
src/aiadvent/
├── agent/          # Core conversational agent
│   ├── core/       # HistoryManager — SQLite session persistence
│   ├── memory/     # Memory strategies (sliding window, sticky facts, branching, memory layers)
│   ├── features/   # UserProfile, InvariantsManager
│   ├── state/      # TaskStateMachine, TransitionController
│   ├── mcp/        # MCPClient — Model Context Protocol integration
│   └── utils/      # TokenCounter, CompletionValidator, ApprovalGates
├── assistant/      # Developer assistant CLI (RAG + git context)
├── reviewer/       # Automated AI code review for PRs
├── indexer/        # RAG pipeline: loading, chunking, embedding, vector search, reranking
├── orchestrator/   # Multi-server MCP orchestrator with tool-call loop
├── pipeline/       # MCP pipeline: search → summarize → save
├── scheduler/      # Background task scheduler with worker
├── server/         # Private LLM API Gateway (FastAPI proxy to Ollama)
└── mcp_server/     # MCP servers (git, pipeline, scheduler)
```

## Prerequisites

- Python 3.8+
- Virtual environment (recommended)
- OpenAI API key **or** [Ollama](https://ollama.com) installed locally

## Setup

### 1. Create Virtual Environment
```bash
python3 -m venv venv
source venv/bin/activate
```

### 2. Install Dependencies
```bash
pip install -e .
```

### 3. Set Environment Variables
For OpenAI:
```bash
export OPENAI_API_KEY='your-openai-api-key-here'
```

For local LLM (Ollama) — no API key needed.

### 4. Local LLM Setup (Ollama)

```bash
brew install ollama
ollama serve
ollama pull llama3.2
```

When starting the agent, select "Ollama (local)" as the provider. The app will list all locally available models.

## CLI Tools

| Command | Description |
|---------|-------------|
| `agent` | Interactive conversational agent with sessions, profiles, memory strategies |
| `assistant start` | Developer assistant — RAG over project docs + git context |
| `reviewer` | AI code reviewer — analyzes git diff with RAG context |
| `scheduler start` | Background worker for scheduled tasks and reminders |
| `pipeline "query"` | MCP pipeline: search → summarize → save to file |
| `orchestrator` | Multi-MCP-server orchestrator with tool-call loop |
| `indexer` | Build/manage RAG vector indexes |
| `llm-server` | Private LLM API Gateway (FastAPI proxy to Ollama) |

---

## Core Modules

### Agent (`agent/agent.py` → class `Agent`)

Central conversational agent that wraps LLM interactions with session management, memory strategies, and tool integration.

**Key responsibilities:**
- Manages conversation history and token counting via `tiktoken`
- Supports OpenAI and Ollama providers (auto-configures token limits: 5000 for OpenAI, 8192 for Ollama)
- Integrates RAG search — injects relevant documentation context into prompts via `_inject_rag_context()`
- Connects to MCP servers for tool calling (`init_mcp()`, `call_mcp_tool()`)
- Enforces invariants — checks user requests against constraints before processing
- Detects task phases automatically (planning → execution → validation → done)
- Supports 4 memory strategies selected at init via `strategy` parameter

**Constructor parameters:**
- `api_key`, `model`, `provider` — LLM configuration
- `strategy` — one of `sliding_window`, `sticky_facts`, `branching`, `memory_layers`
- `rag_store`, `rag_embedder` — optional RAG integration
- `mcp_server_configs` — list of MCP servers to connect to

### Memory Strategies (`agent/memory/`)

| Class | Strategy | How it works |
|-------|----------|-------------|
| `ContextCompressor` | `sliding_window` | Keeps recent messages in full, compresses older ones into summaries via LLM |
| `StickyFactsManager` | `sticky_facts` | Extracts key facts (goals, constraints, decisions) from conversation; facts persist across context resets |
| `BranchingManager` | `branching` | Creates checkpoints and branches; switch between conversation branches without losing history |
| `MemoryManager` + `LongTermMemoryManager` | `memory_layers` | Combines long-term memory with sticky facts; auto-extracts user profile and stores solutions across sessions |

### Task State Machine (`agent/state/task_state.py` → class `TaskStateMachine`)

Tracks task execution through phases: **planning → execution → validation → done**.

- `detect_and_update(user_input, ai_response)` — auto-detects phase from conversation
- `transition_to_next_phase()` — explicit phase transition
- `get_confirmation_prompt()` — generates phase-appropriate confirmation
- State persists across session restarts via `HistoryManager`
- Optional strict enforcement via `InvariantsManager` (prevents skipping phases)

### Invariants (`agent/features/invariants.py` → class `InvariantsManager`)

Unchangeable constraints that guide AI reasoning. When a user request violates an invariant, the agent refuses with an explanation.

- Categories: Architecture, Technical, Stack, Business rules
- Priority levels: Critical, High, Medium
- `check_violation(session_id, context)` → `(violates, violated_list, explanation)`
- Stored in SQLite, persist across sessions

### User Profiles (`agent/features/user_profile.py` → class `UserProfile`)

Personalizes AI responses based on user preferences:
- Communication style (formal/casual/technical)
- Response format (concise/detailed/structured)
- Language, domain expertise, custom constraints
- Linked to sessions, enhances system prompt via `get_system_prompt_enhancement()`

---

## RAG Pipeline (`indexer/`)

Retrieval-Augmented Generation pipeline for grounding LLM answers in project documentation and code.

### Components

| Class | File | Purpose |
|-------|------|---------|
| `Document` | `loader.py` | Loaded file with text + metadata. Supports `.md`, `.py`, `.txt`, `.pdf`, `.toml` |
| `Chunk` | `chunker.py` | Text fragment with metadata. Two strategies: `fixed` (character windows with overlap) and `structural` (by headers/functions/paragraphs) |
| `Embedder` | `embedder.py` | Abstract embedding interface. Implementations: `OpenAIEmbedder` (text-embedding-3-small), `OllamaEmbedder` (nomic-embed-text) |
| `VectorStore` | `store.py` | FAISS index + JSON metadata. `build()`, `search()`, `save()`, `load()` |
| `Reranker` | `reranker.py` | Post-retrieval reranking. Strategies: `ThresholdFilter`, `HeuristicReranker` (keyword + distance), `CrossEncoderReranker` (LLM scoring) |
| `LLM` | `rag.py` | Abstract LLM interface for RAG. `OpenAILLM`, `OllamaLLM`. `ask_rag()` — full pipeline: search → augment → generate |

### RAG Flow

```
Question → (optional rewrite) → Embed → FAISS search → (optional rerank) → Build context → LLM → Structured answer with quotes
```

---

## Automated Code Review (`reviewer/`)

AI-powered pull request review that runs as a GitHub Action.

### How it works

1. GitHub Action triggers on `pull_request` (opened/synchronize)
2. `reviewer` CLI gets `git diff` between base branch and HEAD
3. Reads changed file contents
4. Builds RAG index from project docs and source code
5. Searches for relevant context (documentation, related code)
6. Sends diff + file contents + RAG context to LLM with code review prompt
7. LLM returns structured review: bugs, architectural issues, recommendations
8. Result is posted as a PR comment via `gh pr comment`

### Local usage

```bash
# Review current branch vs main
python -m aiadvent.reviewer.cli --base-branch main

# Save to file
python -m aiadvent.reviewer.cli --base-branch main --output review.md

# Use Ollama locally
python -m aiadvent.reviewer.cli --base-branch main --provider ollama --model llama3.2
```

### GitHub Actions setup

1. Add `OPENAI_API_KEY` to repository **Settings → Secrets → Actions**
2. The workflow file `.github/workflows/ai-review.yml` triggers automatically on PRs
3. Review appears as a PR comment within ~1-2 minutes

### Key classes

| Class/Function | File | Purpose |
|---------------|------|---------|
| `review_pr()` | `reviewer.py` | Core: takes diff + files + RAG store → returns `ReviewResult` |
| `get_pr_diff()` | `reviewer.py` | Runs `git diff base...HEAD` |
| `search_rag_context()` | `reviewer.py` | Searches vector index for context relevant to changes |
| `run_review()` | `cli.py` | Full pipeline: diff → index → LLM → output |

---

## MCP Integration (`agent/mcp/`, `mcp_server/`)

[Model Context Protocol](https://modelcontextprotocol.io/) integration for tool calling.

### MCP Servers (provided)

| Server | File | Tools |
|--------|------|-------|
| Git | `mcp_server/git_server.py` | `git_branch`, `git_diff`, `git_list_files` |
| Pipeline | `mcp_server/pipeline_server.py` | `search`, `summarize`, `save_to_file` |
| Scheduler | `mcp_server/scheduler_server.py` | Task management tools |

### Orchestrator (`orchestrator/orchestrator.py` → class `Orchestrator`)

Connects to multiple MCP servers simultaneously, exposes all tools to OpenAI function calling, and runs an autonomous tool-call loop until the model produces a final answer.

```
User message → OpenAI (with tools) → tool_call → MCP server → result → OpenAI → ... → final answer
```

---

## LLM API Gateway (`server/`)

Private FastAPI proxy to Ollama with OpenAI-compatible API format.

- Authentication via `Authorization: Bearer <key>` header
- Rate limiting via `slowapi` (configurable, default: 10/minute)
- Context length enforcement (default: 8192 tokens)
- Streaming support
- Endpoints: `GET /health`, `GET /v1/models`, `POST /v1/chat/completions`

Configuration via environment variables: `OLLAMA_BASE_URL`, `LLM_API_KEY`, `RATE_LIMIT`, `MAX_CONTEXT_TOKENS`.

---

## Scheduler (`scheduler/`)

Background task execution system.

| Class | Purpose |
|-------|---------|
| `TaskScheduler` | Manages tasks: add reminders, periodic tasks, get due tasks, reschedule |
| `SchedulerWorker` | Async worker loop: checks for due tasks, executes them, handles errors |
| `SchedulerStorage` | SQLite persistence for tasks and execution results |

Supports task types: `reminder` (one-time) and `data_collection` (periodic). See [Scheduler Documentation](src/aiadvent/scheduler/README.md).

---

## Session Management

Sessions are stored in SQLite (`src/aiadvent/history/conversations.db`) and persist across restarts.

- Create, load, switch, delete sessions
- Each session stores: messages, strategy, model, system prompt, task state, sticky facts, invariants, user profile link

---

## Available Agent Commands

**General:** `/help`, `/exit`, `/quit`, `/clear`, `/state`, `/sessions`, `/delete`

**Personalization:** `/profile create|list|switch|show|clear`

**Invariants:** `/invariant add|list|show|delete`

**Strategy-specific:**
- Sliding Window: `/compression [on|off|status]`
- Sticky Facts: `/facts`
- Branching: `/checkpoint [name]`, `/branch [create|switch|list]`
