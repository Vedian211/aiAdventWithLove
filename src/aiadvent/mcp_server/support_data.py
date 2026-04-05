"""Mock CRM data: users and support tickets with realistic project-related issues."""

USERS = [
    {"id": 1, "name": "Олег Петренко", "email": "oleg@example.com", "plan": "pro", "registered_at": "2026-01-15"},
    {"id": 2, "name": "Мария Коваленко", "email": "maria@example.com", "plan": "free", "registered_at": "2026-02-20"},
    {"id": 3, "name": "Дмитрий Сидоров", "email": "dmitry@example.com", "plan": "pro", "registered_at": "2026-03-01"},
    {"id": 4, "name": "Anna Schmidt", "email": "anna@example.com", "plan": "free", "registered_at": "2026-03-10"},
    {"id": 5, "name": "John Davis", "email": "john@example.com", "plan": "pro", "registered_at": "2026-01-05"},
]

TICKETS = [
    {
        "id": 101,
        "user_id": 1,
        "subject": "Не могу подключиться к Ollama",
        "status": "open",
        "category": "connection",
        "created_at": "2026-04-01",
        "messages": [
            {"role": "user", "text": "Запускаю agent, выбираю Ollama, но получаю ошибку 'Cannot connect to Ollama. Is it running?'. Ollama установлена через brew."},
            {"role": "support", "text": "Попробуйте выполнить 'ollama serve' в отдельном терминале."},
            {"role": "user", "text": "Сделал, но всё равно ошибка. Порт 11434 занят другим процессом."},
        ],
    },
    {
        "id": 102,
        "user_id": 2,
        "subject": "RAG не находит документы после индексации",
        "status": "in_progress",
        "category": "rag",
        "created_at": "2026-04-02",
        "messages": [
            {"role": "user", "text": "Проиндексировала документы через assistant, но на вопросы отвечает 'Релевантная документация не найдена'."},
            {"role": "support", "text": "Какой провайдер используете для эмбеддингов?"},
            {"role": "user", "text": "Ollama. Модель nomic-embed-text скачана."},
        ],
    },
    {
        "id": 103,
        "user_id": 3,
        "subject": "Ошибка API key при использовании OpenAI",
        "status": "resolved",
        "category": "auth",
        "created_at": "2026-03-28",
        "messages": [
            {"role": "user", "text": "Получаю 'Please set OPENAI_API_KEY environment variable', хотя ключ установлен."},
            {"role": "support", "text": "Проверьте что ключ установлен в том же терминале где запускаете агент. Выполните: echo $OPENAI_API_KEY"},
            {"role": "user", "text": "Понял, я устанавливал в другом терминале. Спасибо!"},
        ],
    },
    {
        "id": 104,
        "user_id": 4,
        "subject": "Embedding model not found при запуске assistant",
        "status": "open",
        "category": "rag",
        "created_at": "2026-04-03",
        "messages": [
            {"role": "user", "text": "When I run 'assistant start' with Ollama, I get 'Embedding model not found'. I have llama3.2 installed."},
        ],
    },
    {
        "id": 105,
        "user_id": 5,
        "subject": "Agent забывает контекст после 5-6 сообщений",
        "status": "open",
        "category": "memory",
        "created_at": "2026-04-04",
        "messages": [
            {"role": "user", "text": "I'm using the agent with sliding window strategy. After about 5-6 messages it completely forgets what we discussed. Token limit warning appears."},
            {"role": "support", "text": "The default token limit is 5000 for OpenAI. Try enabling compression with /compression on, or switch to sticky_facts strategy."},
        ],
    },
    {
        "id": 106,
        "user_id": 1,
        "subject": "HTTP сервер возвращает 429 Too Many Requests",
        "status": "in_progress",
        "category": "server",
        "created_at": "2026-04-05",
        "messages": [
            {"role": "user", "text": "Запустил llm-server, но при нагрузочном тестировании получаю 429. Как увеличить лимит?"},
        ],
    },
]


def get_user(user_id: int) -> dict:
    for u in USERS:
        if u["id"] == user_id:
            return u
    return {"error": f"User {user_id} not found"}


def get_user_tickets(user_id: int) -> list:
    return [t for t in TICKETS if t["user_id"] == user_id]


def get_ticket(ticket_id: int) -> dict:
    for t in TICKETS:
        if t["id"] == ticket_id:
            return t
    return {"error": f"Ticket {ticket_id} not found"}


def search_tickets(status: str = None, category: str = None) -> list:
    results = TICKETS
    if status:
        results = [t for t in results if t["status"] == status]
    if category:
        results = [t for t in results if t["category"] == category]
    return results
