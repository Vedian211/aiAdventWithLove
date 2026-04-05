# Руководство по установке — AI Advent With Love

## Требования

- Python 3.8+ (рекомендуется 3.12+)
- pip
- Один из LLM-провайдеров: OpenAI API ключ или Ollama (локально)

## Быстрый старт

### 1. Клонирование и окружение
```bash
git clone <repo-url>
cd AiAdventWithLove
python3 -m venv venv
source venv/bin/activate
pip install -e .
```

### 2. Настройка LLM-провайдера

#### Вариант A: OpenAI
```bash
export OPENAI_API_KEY='sk-your-key-here'
```

#### Вариант B: Ollama (локальный, бесплатный)
```bash
brew install ollama
ollama serve          # в отдельном терминале
ollama pull llama3.2  # скачать модель
ollama pull nomic-embed-text  # для RAG-эмбеддингов
```

### 3. Запуск

| Команда | Описание |
|---------|----------|
| `agent` | Интерактивный AI-агент с сессиями и памятью |
| `assistant start` | RAG-ассистент по документации проекта |
| `scheduler start` | Фоновый планировщик задач |
| `llm-server` | HTTP API gateway для LLM |
| `indexer` | Индексация документов для RAG |
| `support` | HTTP-сервер поддержки пользователей |

## Проверка установки

### Проверка Ollama
```bash
curl http://localhost:11434/api/tags
# Должен вернуть JSON со списком моделей
```

### Проверка OpenAI
```bash
python3 -c "from openai import OpenAI; print(OpenAI().models.list().data[0].id)"
# Должен вывести название модели
```

### Проверка HTTP-сервера
```bash
llm-server &
curl http://localhost:8000/health
# {"status": "ok", "ollama": "connected"}
```

## Структура проекта

```
src/aiadvent/
  agent/       — интерактивный AI-агент (сессии, память, MCP)
  assistant/   — RAG-ассистент по документации
  support/     — HTTP-сервер поддержки пользователей
  indexer/     — индексация и RAG-пайплайн (FAISS)
  mcp_server/  — MCP-серверы (git, mock API, CRM, scheduler)
  scheduler/   — фоновый планировщик задач
  server/      — HTTP API gateway для LLM
  pipeline/    — пайплайн обработки
  orchestrator/— оркестратор задач
  reviewer/    — код-ревьюер
```

## Переменные окружения

| Переменная | По умолчанию | Описание |
|-----------|-------------|----------|
| `OPENAI_API_KEY` | — | API ключ OpenAI |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | URL Ollama-сервера |
| `LLM_API_KEY` | `change-me-in-production` | Ключ для HTTP gateway |
| `RATE_LIMIT` | `10/minute` | Лимит запросов к gateway |
| `MAX_CONTEXT_TOKENS` | `8192` | Макс. токенов контекста |
