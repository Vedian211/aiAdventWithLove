import os
import sys
import time
from rich.console import Console
from rich.markdown import Markdown
from rich.live import Live
from rich.spinner import Spinner
from aiadvent.agent import Agent


def select_or_create_session(agent: Agent) -> bool:
    """Show session selection UI. Returns True if session selected/created, False to exit"""
    sessions = agent.list_sessions()
    is_new_session = False
    
    print("\n=== Available Sessions ===")
    if sessions:
        for idx, session in enumerate(sessions, 1):
            # Convert Unix timestamp to readable format
            from datetime import datetime
            last_updated = datetime.fromtimestamp(session['last_updated']).strftime('%Y-%m-%d %H:%M:%S')
            print(f"{idx}. {session['name']} ({session['strategy']}) - Last updated: {last_updated}")
        print(f"{len(sessions) + 1}. Create new session")
    else:
        print("No existing sessions found.")
        print("1. Create new session")
    
    print("0. Exit")
    
    while True:
        try:
            choice = input("\nSelect option: ").strip()
            
            if choice == "0":
                return False
            
            choice_num = int(choice)
            
            # Create new session
            if (sessions and choice_num == len(sessions) + 1) or (not sessions and choice_num == 1):
                agent.create_session("New Chat")
                
                # Ask about strict phase enforcement
                print("\n=== Phase Enforcement ===")
                print("Enable strict phase sequence enforcement?")
                print("(Requires: Planning → Execution → Validation → Done)")
                phase_choice = input("Enable? (y/n) [n]: ").strip().lower()
                
                if phase_choice == 'y':
                    invariant_id = agent.invariants_manager.create_phase_sequence_invariant(agent.session_id)
                    agent.task_state._strict_phases_enabled = True
                    print(f"✓ Strict phase enforcement enabled (Invariant ID: {invariant_id})")
                    # Rebuild system prompt to include the invariant
                    agent._rebuild_system_prompt()
                else:
                    print("✓ Phase enforcement disabled (flexible workflow)")
                
                print(f"\n✓ Created new session\n")
                return True
            
            # Load existing session
            if sessions and 1 <= choice_num <= len(sessions):
                session = sessions[choice_num - 1]
                print(f"Loading session '{session['name']}'...\n")
                agent.load_session(session['id'])
                
                console = Console()
                
                # Replay chat history (skip system prompt)
                for msg in agent.messages:
                    if msg["role"] == "system":
                        continue
                    
                    if msg["role"] == "user":
                        # Show user input with prompt style in green
                        token_count = agent.count_tokens()
                        percentage = int((token_count / agent.TOKEN_LIMIT) * 100)
                        console.print(f"[{percentage}%] > {msg['content']}", style="bold green")
                        print()
                    elif msg["role"] == "assistant":
                        # Show assistant response with markdown
                        console.print(Markdown(msg['content']))
                        print()
                
                return True
            
            print("Invalid choice. Please try again.")
            
        except (ValueError, KeyboardInterrupt):
            print("\nInvalid input. Please enter a number.")
            continue


def delete_session_command():
    """Standalone command to delete sessions"""
    from aiadvent.agent.history import HistoryManager
    
    manager = HistoryManager()
    sessions = manager.list_sessions()
    
    if not sessions:
        print("No sessions found.")
        return
    
    print("\n=== Available Sessions ===")
    for idx, session in enumerate(sessions, 1):
        from datetime import datetime
        last_updated = datetime.fromtimestamp(session['last_updated']).strftime('%Y-%m-%d %H:%M:%S')
        print(f"{idx}. {session['name']} (Last updated: {last_updated})")
    print("0. Cancel")
    
    try:
        choice = input("\nSelect session to delete: ").strip()
        
        if choice == "0":
            print("Cancelled.")
            return
        
        choice_num = int(choice)
        
        if 1 <= choice_num <= len(sessions):
            session_to_delete = sessions[choice_num - 1]
            confirm = input(f"Delete '{session_to_delete['name']}'? (yes/no): ").strip().lower()
            
            if confirm == "yes":
                manager.delete_session(session_to_delete['id'])
                print(f"✓ Deleted session: {session_to_delete['name']}")
            else:
                print("Cancelled.")
        else:
            print("Invalid choice.")
    
    except (ValueError, KeyboardInterrupt):
        print("\nCancelled.")


def select_provider_and_model():
    """Select LLM provider and model. Returns (api_key, model, base_url, provider)."""
    print("\n=== Select LLM Provider ===")
    print("1. OpenAI")
    print("2. Ollama (local)")
    print("3. Remote LLM server")

    while True:
        choice = input("\nSelect provider (1/2/3): ").strip()
        if choice in ("1", "2", "3"):
            break
        print("Invalid choice.")

    if choice == "1":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("Error: Please set OPENAI_API_KEY environment variable")
            return None
        print("\nChoose model:")
        print("1 - gpt-4o-mini")
        print("2 - gpt-4o")
        print("3 - gpt-4.1-nano")
        while True:
            m = input("Enter choice: ").strip()
            models = {"1": "gpt-4o-mini", "2": "gpt-4o", "3": "gpt-4.1-nano"}
            if m in models:
                return api_key, models[m], None, "openai"
            print("Invalid choice.")
    elif choice == "2":
        # Ollama — list available models
        try:
            import requests
            resp = requests.get("http://localhost:11434/api/tags", timeout=5)
            resp.raise_for_status()
            ollama_models = [m["name"] for m in resp.json().get("models", [])]
        except Exception:
            print("Error: Cannot connect to Ollama. Is it running? (ollama serve)")
            return None

        if not ollama_models:
            print("No models found. Pull one first: ollama pull llama3.2")
            return None

        print("\nAvailable Ollama models:")
        for idx, name in enumerate(ollama_models, 1):
            print(f"  {idx}. {name}")

        while True:
            m = input("\nSelect model: ").strip()
            try:
                model = ollama_models[int(m) - 1]
                return "ollama", model, "http://localhost:11434/v1", "ollama"
            except (ValueError, IndexError):
                print("Invalid choice.")
    elif choice == "3":
        # Remote LLM server
        default_url = os.getenv("LLM_SERVER_URL", "")
        url = input(f"\nServer URL [{default_url or 'https://your-server:8000'}]: ").strip() or default_url
        if not url:
            print("Error: No URL provided. Set LLM_SERVER_URL or enter manually.")
            return None
        api_key = input("API key: ").strip()
        if not api_key:
            print("Error: API key required.")
            return None

        try:
            import requests
            resp = requests.get(
                f"{url}/v1/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10,
            )
            resp.raise_for_status()
            models = [m["id"] for m in resp.json().get("data", [])]
        except Exception as e:
            print(f"Error: Cannot connect to {url} — {e}")
            return None

        if not models:
            print("No models available on remote server.")
            return None

        print("\nAvailable models:")
        for idx, name in enumerate(models, 1):
            print(f"  {idx}. {name}")

        while True:
            m = input("\nSelect model: ").strip()
            try:
                model = models[int(m) - 1]
                return api_key, model, f"{url}/v1", "ollama"
            except (ValueError, IndexError):
                print("Invalid choice.")


def start():
    """Start the AI agent interactive session"""
    result = select_provider_and_model()
    if not result:
        return
    api_key, model, base_url, provider = result
    
    # Parse optional LLM parameters from CLI args
    temperature = None
    max_tokens = None
    for i, arg in enumerate(sys.argv):
        if arg == "--temperature" and i + 1 < len(sys.argv):
            temperature = float(sys.argv[i + 1])
        elif arg == "--max-tokens" and i + 1 < len(sys.argv):
            max_tokens = int(sys.argv[i + 1])
    
    # Parse strategy argument (skip --flag arguments)
    strategy = "sliding_window"  # default
    for i in range(2, len(sys.argv)):
        arg = sys.argv[i]
        if arg.startswith("--"):
            break  # skip named flags
        if arg in ["sliding_window", "sticky_facts", "branching"]:
            strategy = arg
            break
    
    # Enable compression only for sliding_window (for now)
    compression_enabled = (strategy == "sliding_window")
    
    # RAG setup (optional)
    rag_store = None
    rag_embedder = None
    index_dir = os.getenv("RAG_INDEX_DIR")
    if not index_dir:
        # Check CLI args for --index-dir
        for i, arg in enumerate(sys.argv):
            if arg == "--index-dir" and i + 1 < len(sys.argv):
                index_dir = sys.argv[i + 1]
                break
    
    if index_dir and os.path.exists(index_dir):
        try:
            from aiadvent.indexer.store import VectorStore
            from aiadvent.indexer.embedder import get_embedder
            rag_store = VectorStore()
            rag_store.load(index_dir)
            # Determine embedder from stored index metadata
            embedder_name = rag_store.embedder_name
            if "ollama" in embedder_name:
                rag_embedder = get_embedder("ollama")
            else:
                rag_embedder = get_embedder("openai")
            print(f"✓ RAG enabled: {rag_store.size} chunks from {index_dir}")
        except Exception as e:
            print(f"⚠️  RAG index load failed: {e}")
            rag_store = None
            rag_embedder = None
    
    rag_system_suffix = ""
    if rag_store:
        rag_system_suffix = "\n\nУ тебя есть доступ к базе знаний. При ответе на вопросы используй предоставленный контекст из базы знаний. Указывай источники информации."
    
    agent = Agent(
        api_key=api_key,
        model=model,
        system_prompt=("You are a helpful AI assistant using a Branching Dialogue strategy." if strategy == "branching" else "You are a helpful AI assistant.") + rag_system_suffix,
        compression_enabled=compression_enabled,
        strategy=strategy,
        base_url=base_url,
        provider=provider,
        rag_store=rag_store,
        rag_embedder=rag_embedder,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    
    info = f"✓ Provider: {provider} | Model: {model} | Token limit: {agent.TOKEN_LIMIT}"
    if temperature is not None:
        info += f" | Temperature: {temperature}"
    if max_tokens is not None:
        info += f" | Max tokens: {max_tokens}"
    print(info)
    
    # Session selection
    if not select_or_create_session(agent):
        print("Goodbye!")
        return
    
    # Profile selection (optional)
    profiles = agent.history_manager.list_user_profiles()
    
    # Check if session already has a profile
    existing_profile_id = agent.history_manager.get_session_profile(agent.session_id)
    if existing_profile_id:
        agent.set_user_profile(existing_profile_id)
        print(f"✓ Loaded profile: {agent.user_profile.name}\n")
    elif profiles:
        print("\n=== User Profiles ===")
        for idx, p in enumerate(profiles, 1):
            print(f"{idx}. {p['name']} - {p['communication_style']}/{p['response_format']}")
        print(f"{len(profiles) + 1}. Skip (no profile)")
        
        try:
            choice = input("\nSelect profile (or press Enter to skip): ").strip()
            if choice and choice != str(len(profiles) + 1):
                choice_num = int(choice)
                if 1 <= choice_num <= len(profiles):
                    profile_id = profiles[choice_num - 1]['id']
                    agent.set_user_profile(profile_id)
                    print(f"✓ Profile activated\n")
        except (ValueError, KeyboardInterrupt):
            print("Skipping profile selection\n")
    
    console = Console()
    
    # Show available commands based on strategy
    base_commands = "Type '/help' for commands, '/exit' or '/quit' to stop."
    
    console.print(f"AI Agent started ({strategy} strategy). {base_commands}\n", style="bold blue")
    
    first_exchange = True  # Track if this is the first exchange
    
    try:
        while True:
            token_count = agent.count_tokens()
            percentage = int((token_count / agent.TOKEN_LIMIT) * 100)
            
            # Build prompt with task state indicator
            state_display = agent.task_state.get_display()
            prompt = f"[{percentage}%]"
            if state_display:
                prompt += f" {state_display}"
            prompt += " > "
            
            console.print(prompt, style="bold green", end="")
            user_input = input().strip()
            
            if user_input.lower() in ['/exit', '/quit']:
                if agent.total_tokens_used:
                    print(f"\nTotal tokens used in session: {agent.total_tokens_used}")
                print("Goodbye!")
                break
            
            if user_input == "/state":
                state = agent.task_state.get_state()
                if state["phase"]:
                    print(f"\n=== Task State ===")
                    print(f"Phase: {state['phase']}")
                    print(f"Step: {state['step']}/{state['total_steps']}" if state['total_steps'] > 0 else f"Step: {state['step']}")
                    if state['action_description']:
                        print(f"Action: {state['action_description']}")
                    print()
                else:
                    print("\nNo active task state.\n")
                continue
            
            if user_input == "/help":
                console.print("\n=== Available Commands ===", style="bold cyan")
                print("\nGeneral:")
                print("  /help       - Show this help message")
                print("  /exit       - Exit the session")
                print("  /quit       - Exit the session")
                print("  /clear      - Clear conversation history")
                print("  /state      - Show current task state")
                print("  /approve    - Approve transition to next phase")
                print("  /sessions   - Switch to another session")
                print("  /delete     - Delete a session")
                print("  /delete-all - Delete ALL sessions")
                
                print("\nPersonalization:")
                print("  /profile create       - Create new user profile")
                print("  /profile list         - List all profiles")
                print("  /profile switch <id>  - Switch to different profile")
                print("  /profile show         - Show current profile settings")
                print("  /profile clear        - Delete all profiles")
                
                print("\nInvariants:")
                print("  /invariant add              - Add new invariant")
                print("  /invariant list [category]  - List invariants")
                print("  /invariant show <id>        - Show invariant details")
                print("  /invariant delete <id>      - Delete invariant")
                print("  /invariant clear            - Delete all invariants")
                
                if agent.strategy == "sliding_window":
                    print("\nSliding Window Strategy:")
                    print("  /compression [on|off|status] - Toggle or check compression")
                elif agent.strategy == "sticky_facts":
                    print("\nSticky Facts Strategy:")
                    print("  /facts      - View stored facts")
                elif agent.strategy == "branching":
                    print("\nBranching Strategy:")
                    print("  /checkpoint <name>           - Create a checkpoint")
                    print("  /checkpoint                  - List all checkpoints")
                    print("  /branch                      - List all branches")
                    print("  /branch create <checkpoint>  - Create branch from checkpoint")
                    print("  /branch switch <branch_id>   - Switch to a branch")
                
                print()
                continue
            
            if user_input == "/approve":
                print()
                
                # Use streaming for typing animation
                spinner = Spinner("dots", text="Thinking...")
                
                with Live(spinner, console=console, refresh_per_second=10) as live:
                    # Get the response (which calls AI internally)
                    response = agent.handle_phase_transition()
                    
                    # Simulate streaming display
                    time.sleep(0.1)
                    live.update(Markdown(response))
                
                # Display token statistics
                stats = agent.get_token_stats()
                print(f"\n[Tokens - Prompt: {stats['prompt']} | History: {stats['history']} | Response: {stats['response']}]")
                
                # Save to database
                agent.save_message_to_db("user", user_input, stats['prompt'])
                agent.save_message_to_db("assistant", response, stats['response'])
                
                print()
                continue
            
            if user_input == "/clear":
                print(f"[History cleared. Tokens used in session: {agent.total_tokens_used}]\n")
                agent.clear_history()
                continue
            
            if user_input == "/sessions":
                if select_or_create_session(agent):
                    print("Session switched.\n")
                    first_exchange = True  # Reset for new session
                else:
                    print("Staying in current session.\n")
                continue
            
            if user_input == "/delete":
                sessions = agent.list_sessions()
                if not sessions:
                    print("No sessions to delete.\n")
                    continue
                
                print("\n=== Delete Session ===")
                for idx, session in enumerate(sessions, 1):
                    from datetime import datetime
                    last_updated = datetime.fromtimestamp(session['last_updated']).strftime('%Y-%m-%d %H:%M:%S')
                    print(f"{idx}. {session['name']} ({session['strategy']}) - {last_updated}")
                print("0. Cancel")
                
                try:
                    choice = input("\nSelect session to delete: ").strip()
                    if choice == "0":
                        print("Cancelled.\n")
                        continue
                    
                    choice_num = int(choice)
                    if 1 <= choice_num <= len(sessions):
                        session_to_delete = sessions[choice_num - 1]
                        
                        # Confirm deletion
                        confirm = input(f"Delete '{session_to_delete['name']}'? (yes/no): ").strip().lower()
                        if confirm == "yes":
                            agent.history_manager.delete_session(session_to_delete['id'])
                            print(f"✓ Deleted session: {session_to_delete['name']}\n")
                            
                            # If deleted current session, prompt for new one
                            if agent.session_id == session_to_delete['id']:
                                print("Current session was deleted. Please select a new session.")
                                if not select_or_create_session(agent):
                                    print("Goodbye!")
                                    break
                        else:
                            print("Cancelled.\n")
                    else:
                        print("Invalid choice.\n")
                except (ValueError, KeyboardInterrupt):
                    print("\nCancelled.\n")
                continue
            
            if user_input == "/delete-all":
                print("\n⚠️  WARNING: This will delete ALL sessions and data!")
                confirm = input("Type 'DELETE ALL' to confirm: ").strip()
                
                if confirm == "DELETE ALL":
                    agent.history_manager.delete_all_sessions()
                    print("✓ All sessions deleted\n")
                    print("Creating new session...")
                    if not select_or_create_session(agent):
                        print("Goodbye!")
                        break
                else:
                    print("Cancelled.\n")
                continue
            
            # Profile commands
            if user_input.startswith("/profile"):
                from .user_profile import UserProfile
                
                parts = user_input.split(maxsplit=1)
                subcommand = parts[1] if len(parts) > 1 else ""
                
                if subcommand == "create":
                    profile = UserProfile(agent.client, agent.model, agent.history_manager)
                    profile_id = profile.create_profile_interactive()
                    if profile_id:
                        agent.set_user_profile(profile_id)
                        print(f"✓ Profile activated for this session\n")
                    continue
                
                elif subcommand == "list":
                    profiles = agent.history_manager.list_user_profiles()
                    if not profiles:
                        print("\nNo profiles found. Use '/profile create' to create one.\n")
                    else:
                        print("\n=== User Profiles ===")
                        for p in profiles:
                            marker = " (active)" if agent.profile_id == p['id'] else ""
                            print(f"{p['id']}. {p['name']} - {p['communication_style']}/{p['response_format']}{marker}")
                        print()
                    continue
                
                elif subcommand.startswith("switch"):
                    try:
                        profile_id = int(subcommand.split()[1])
                        if agent.set_user_profile(profile_id):
                            print(f"✓ Switched to profile {profile_id}\n")
                        else:
                            print(f"✗ Profile {profile_id} not found\n")
                    except (IndexError, ValueError):
                        print("Usage: /profile switch <id>\n")
                    continue
                
                elif subcommand == "show":
                    if agent.user_profile:
                        print(f"\n{agent.user_profile}\n")
                    else:
                        print("\nNo profile active. Use '/profile create' or '/profile switch <id>'\n")
                    continue
                
                elif subcommand == "clear":
                    confirm = input("Delete ALL profiles? (yes/no): ").strip().lower()
                    if confirm == "yes":
                        agent.history_manager.delete_all_profiles()
                        agent.user_profile = None
                        agent.profile_id = None
                        print("✓ All profiles deleted\n")
                    else:
                        print("Cancelled.\n")
                    continue
                
                else:
                    print("\nProfile commands:")
                    print("  /profile create       - Create new profile")
                    print("  /profile list         - List all profiles")
                    print("  /profile switch <id>  - Switch to profile")
                    print("  /profile show         - Show current profile")
                    print("  /profile clear        - Delete all profiles\n")
                    continue
            
            # Invariant commands
            if user_input.startswith("/invariant"):
                parts = user_input.split(maxsplit=2)
                subcommand = parts[1] if len(parts) > 1 else "list"
                
                if subcommand == "add":
                    invariant_id = agent.invariants_manager.create_interactive(agent.session_id)
                    if invariant_id:
                        agent._rebuild_system_prompt()
                        print()
                    continue
                
                elif subcommand == "list":
                    category = parts[2] if len(parts) > 2 else None
                    invariants = agent.invariants_manager.get_invariants(agent.session_id, category)
                    
                    if not invariants:
                        print("\nNo invariants defined. Use '/invariant add' to create one.\n")
                    else:
                        print("\n=== Invariants ===")
                        for inv in invariants:
                            priority_icon = "🔴" if inv['priority'] == 'critical' else "🟡" if inv['priority'] == 'high' else "🟢"
                            print(f"{priority_icon} [{inv['category'].upper()}] {inv['title']} (ID: {inv['id']})")
                            print(f"   {inv['description']}")
                            if inv['rationale']:
                                print(f"   Rationale: {inv['rationale']}")
                            print()
                    continue
                
                elif subcommand == "show":
                    if len(parts) < 3:
                        print("Usage: /invariant show <id>\n")
                        continue
                    
                    try:
                        inv_id = int(parts[2])
                        invariants = agent.invariants_manager.get_invariants(agent.session_id)
                        inv = next((i for i in invariants if i['id'] == inv_id), None)
                        
                        if inv:
                            from datetime import datetime
                            priority_icon = "🔴" if inv['priority'] == 'critical' else "🟡" if inv['priority'] == 'high' else "🟢"
                            print(f"\n{priority_icon} Invariant #{inv['id']}")
                            print(f"Category: {inv['category']}")
                            print(f"Title: {inv['title']}")
                            print(f"Description: {inv['description']}")
                            if inv['rationale']:
                                print(f"Rationale: {inv['rationale']}")
                            print(f"Priority: {inv['priority']}")
                            created = datetime.fromtimestamp(inv['created_at']).strftime('%Y-%m-%d %H:%M:%S')
                            print(f"Created: {created}\n")
                        else:
                            print(f"✗ Invariant {inv_id} not found\n")
                    except ValueError:
                        print("Invalid invariant ID\n")
                    continue
                
                elif subcommand == "delete":
                    if len(parts) < 3:
                        print("Usage: /invariant delete <id>\n")
                        continue
                    
                    try:
                        inv_id = int(parts[2])
                        agent.invariants_manager.delete_invariant(inv_id)
                        agent._rebuild_system_prompt()
                        print(f"✓ Invariant {inv_id} deleted\n")
                    except ValueError:
                        print("Invalid invariant ID\n")
                    continue
                
                elif subcommand == "clear":
                    invariants = agent.invariants_manager.get_invariants(agent.session_id)
                    if not invariants:
                        print("\nNo invariants to delete.\n")
                        continue
                    
                    print(f"\n⚠️  WARNING: This will delete ALL {len(invariants)} invariant(s) for this session!")
                    confirm = input("Type 'yes' to confirm: ").strip().lower()
                    
                    if confirm == "yes":
                        agent.invariants_manager.delete_all_invariants(agent.session_id)
                        agent._rebuild_system_prompt()
                        print("✓ All invariants deleted\n")
                    else:
                        print("Cancelled.\n")
                    continue
                
                else:
                    print("\nInvariant commands:")
                    print("  /invariant add              - Add new invariant")
                    print("  /invariant list [category]  - List invariants")
                    print("  /invariant show <id>        - Show invariant details")
                    print("  /invariant delete <id>      - Delete invariant")
                    print("  /invariant clear            - Delete all invariants\n")
                    continue
            
            if user_input.startswith("/compression"):
                parts = user_input.split()
                
                # Toggle compression
                if len(parts) == 1 or (len(parts) == 2 and parts[1] == "status"):
                    status = "enabled" if agent.compression_enabled else "disabled"
                    print(f"\nCompression: {status}")
                    
                    if agent.compression_enabled:
                        stats = agent.get_compression_stats()
                        if stats and stats['original'] > 0:
                            print(f"  Original tokens: {stats['original']}")
                            print(f"  Compressed tokens: {stats['compressed']}")
                            print(f"  Tokens saved: {stats['saved']}")
                            print(f"  Compression ratio: {stats['ratio']:.1f}%")
                        else:
                            print("  No compression stats yet (conversation too short)")
                    print()
                    continue
                
                if len(parts) == 2 and parts[1] in ["on", "off"]:
                    enabled = parts[1] == "on"
                    agent.toggle_compression(enabled)
                    status = "enabled" if enabled else "disabled"
                    print(f"\n✓ Compression {status}\n")
                    continue
                
                print("\nUsage: /compression [on|off|status]\n")
                continue
            
            if user_input == "/facts":
                if agent.sticky_facts_manager:
                    stats = agent.sticky_facts_manager.get_stats()
                    if stats["total_facts"] > 0:
                        import json
                        print("\n=== Sticky Facts ===")
                        for key, value in stats["facts"].items():
                            if value:
                                if isinstance(value, (dict, list)):
                                    print(f"  {key}:")
                                    print(f"    {json.dumps(value, indent=4)}")
                                else:
                                    print(f"  {key}: {value}")
                        print()
                    else:
                        print("\nNo facts stored yet.\n")
                else:
                    print("\nSticky facts not enabled for this session.\n")
                continue
            
            if user_input.startswith("/checkpoint"):
                if not agent.branching_manager:
                    print("\nBranching not enabled for this session.\n")
                    continue
                
                parts = user_input.split(maxsplit=1)
                if len(parts) == 1:
                    # List checkpoints
                    checkpoints = agent.branching_manager.list_checkpoints()
                    if checkpoints:
                        print("\n=== Checkpoints ===")
                        for cp in checkpoints:
                            print(f"  {cp['id']}: {cp['name']} ({cp['message_count']} messages)")
                        print()
                    else:
                        print("\nNo checkpoints created yet.\n")
                else:
                    # Create checkpoint
                    name = parts[1]
                    cp_id = agent.branching_manager.create_checkpoint(name, agent.messages)
                    print(f"\n✓ Created checkpoint '{name}' ({cp_id})\n")
                continue
            
            if user_input.startswith("/branch"):
                if not agent.branching_manager:
                    print("\nBranching not enabled for this session.\n")
                    continue
                
                parts = user_input.split()
                
                if len(parts) == 1:
                    # List branches
                    branches = agent.branching_manager.list_branches()
                    if branches:
                        print("\n=== Branches ===")
                        for br in branches:
                            active = " (active)" if br['active'] else ""
                            print(f"  {br['id']}: {br['name']} from {br['checkpoint_id']} ({br['message_count']} messages){active}")
                        print()
                    else:
                        print("\nNo branches created yet.\n")
                elif len(parts) == 3 and parts[1] == "create":
                    # Create branch: /branch create <checkpoint_id> <name>
                    checkpoint_id = parts[2]
                    name = input("Branch name: ").strip()
                    br_id = agent.branching_manager.create_branch(checkpoint_id, name, agent.messages)
                    if br_id:
                        print(f"\n✓ Created branch '{name}' ({br_id}) from {checkpoint_id}\n")
                    else:
                        print(f"\n✗ Checkpoint {checkpoint_id} not found\n")
                elif len(parts) == 3 and parts[1] == "switch":
                    # Switch branch: /branch switch <branch_id>
                    branch_id = parts[2]
                    messages = agent.branching_manager.switch_branch(branch_id)
                    if messages:
                        agent.messages = messages
                        print(f"\n✓ Switched to branch {branch_id}\n")
                    else:
                        print(f"\n✗ Branch {branch_id} not found\n")
                else:
                    print("\nUsage:")
                    print("  /branch                    - List all branches")
                    print("  /branch create <cp_id>     - Create branch from checkpoint")
                    print("  /branch switch <br_id>     - Switch to branch\n")
                continue
            
            if not user_input.strip():
                continue
            
            try:
                print()
                
                spinner = Spinner("dots", text="Thinking...")
                
                with Live(spinner, console=console, refresh_per_second=10) as live:
                    stream = agent.think_stream(user_input)
                    
                    response_content = ""
                    
                    for chunk in stream:
                        if chunk.choices and chunk.choices[0].delta.content:
                            content = chunk.choices[0].delta.content
                            response_content += content
                        
                        # Track token usage from stream
                        if chunk.usage:
                            agent.total_tokens_used += chunk.usage.total_tokens
                    
                    # Show complete response at once
                    live.update(Markdown(response_content))
                
                # Add confirmation prompt if needed
                confirmation_prompt = agent.task_state.get_confirmation_prompt()
                if confirmation_prompt:
                    console.print(confirmation_prompt)
                
                # Display RAG sources if available
                if agent.rag_store and agent.last_rag_sources:
                    if not agent.last_rag_confident:
                        console.print("\n⚠️  Низкая релевантность контекста в базе знаний", style="yellow")
                    else:
                        console.print("\n📚 Источники:", style="cyan")
                        for s in agent.last_rag_sources:
                            if s["distance"] <= agent.rag_threshold:
                                console.print(f"   [{s['distance']:.4f}] {s['source']}", style="dim")
                
                # Add response to agent's history (without confirmation prompt)
                agent.add_message("assistant", response_content)
                
                # Update task state
                agent.task_state.detect_and_update(user_input, response_content)
                if agent.session_id:
                    agent.history_manager.save_task_state(agent.session_id, agent.task_state.get_state())
                
                # Count response tokens
                agent.set_last_response_tokens(response_content)
                
                # Display token statistics
                stats = agent.get_token_stats()
                
                if agent.compression_enabled and "compression" in stats and stats["compression"]["original"] > 0:
                    comp = stats["compression"]
                    print(f"\n[Tokens - Prompt: {stats['prompt']} | History: {stats['history']} | Compressed: {comp['original']}→{comp['compressed']} ({comp['ratio']:.1f}% saved) | Response: {stats['response']}]")
                elif agent.sticky_facts_manager and "sticky_facts" in stats:
                    facts = stats["sticky_facts"]
                    print(f"\n[Tokens - Prompt: {stats['prompt']} | History: {stats['history']} | Response: {stats['response']} | Facts: {facts['total_facts']}]")
                elif agent.branching_manager and "branching" in stats:
                    branching = stats["branching"]
                    branch_info = f" | Branch: {branching['current_branch']}" if branching['current_branch'] else ""
                    print(f"\n[Tokens - Prompt: {stats['prompt']} | History: {stats['history']} | Response: {stats['response']} | Checkpoints: {branching['checkpoints']} | Branches: {branching['branches']}{branch_info}]")
                else:
                    print(f"\n[Tokens - Prompt: {stats['prompt']} | History: {stats['history']} | Response: {stats['response']}]")
                
                # Save to database
                agent.save_message_to_db("user", user_input, stats['prompt'])
                agent.save_message_to_db("assistant", response_content, stats['response'])
                
                # Save facts only if using sticky facts strategy
                if agent.strategy == "sticky_facts" and agent.sticky_facts_manager:
                    agent.save_facts()
                
                # Generate title after first exchange for new sessions
                if first_exchange:
                    sessions = agent.list_sessions()
                    current_session = next((s for s in sessions if s['id'] == agent.session_id), None)
                    if current_session and current_session['name'] == "New Chat":
                        print("Generating session title...")
                        title = agent.generate_session_title()
                        agent.update_session_name(title)
                        print(f"Session titled: {title}\n")
                    first_exchange = False
                
                print()
                
                # Check token limit after response
                is_warning, token_count = agent.check_token_limit()
                if is_warning:
                    print(f"⚠️  Warning: Context window at {token_count}/{agent.TOKEN_LIMIT} tokens ({int(token_count/agent.TOKEN_LIMIT*100)}%)")
                    print("Consider using '/clear' to reset conversation history.\n")
                    
            except ConnectionError as e:
                console.print(f"\n⚠️  {e}", style="bold red")
                console.print("Check that your LLM provider is running and accessible.\n", style="yellow")
                continue
            except KeyboardInterrupt:
                print("\n[Cancelled]\n")
                continue
                
    except KeyboardInterrupt:
        if agent.total_tokens_used:
            print(f"\n\nTotal tokens used in session: {agent.total_tokens_used}")
        print("Goodbye!")


def clear_database_command():
    """Clear all sessions from database"""
    print("\n⚠️  WARNING: This will delete ALL sessions and data!")
    confirm = input("Type 'yes' to confirm: ").strip().lower()
    
    if confirm != 'yes':
        print("Cancelled.")
        return
    
    from pathlib import Path
    db_path = Path(__file__).parent.parent / "history" / "conversations.db"
    
    if db_path.exists():
        db_path.unlink()
        print("✅ Database cleared successfully!")
    else:
        print("No database found.")


def main():
    """Main entry point for agent CLI"""
    if len(sys.argv) < 2:
        print("Usage: agent <command> [strategy]")
        print("Commands:")
        print("  start [strategy]  Start the AI agent")
        print("  delete            Delete a session")
        print("  clear database    Clear all sessions")
        print("\nStrategies:")
        print("  sliding_window    Use sliding window compression (default)")
        print("  sticky_facts      Use sticky facts (coming soon)")
        print("  branching         Use branching (coming soon)")
        return
    
    command = sys.argv[1]
    
    if command == "start":
        start()
    elif command == "delete":
        delete_session_command()
    elif command == "clear" and len(sys.argv) > 2 and sys.argv[2] == "database":
        clear_database_command()
    else:
        print(f"Unknown command: {command}")
        print("Available commands: start, delete, clear database")


if __name__ == "__main__":
    main()
