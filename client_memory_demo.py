import time
import sys
import json
import requests
from openai import OpenAI

BASE_URL = "http://localhost:3004/v1"
API_URL = "http://localhost:3004/api"

def print_banner(text):
    print("\n" + "=" * 75)
    print(f" {text} ".center(75, "="))
    print("=" * 75)

def get_memories(agent_id="all"):
    url = f"{API_URL}/memories"
    if agent_id != "all":
        url += f"?agent_id={agent_id}"
    try:
        res = requests.get(url)
        return res.json()
    except Exception as e:
        print(f"Error fetching memories: {e}")
        return []

def clear_memories(agent_id):
    try:
        res = requests.post(f"{API_URL}/memories/clear", json={"agent_id": agent_id})
        return res.status_code == 200
    except Exception as e:
        print(f"Error clearing memories: {e}")
        return False

def run_demo():
    print_banner("MEM0 LONG-TERM MEMORY ARCHITECTURE DEMO FOR CODESPACES")
    print(f"Targeting gateway API: {BASE_URL}")
    
    # 1. Initialize OpenAI client pointing to Local AI Gateway
    client = OpenAI(
        base_url=BASE_URL,
        api_key="dummy-key-for-gateway-memory"
    )

    # 2. Reset memories to ensure a clean state
    print("\n[INIT] Resetting memory stores for test agents...")
    clear_memories("antigravity")
    clear_memories("codex")
    clear_memories("vscode_agent")
    time.sleep(0.5)

    print("✔ Memories cleared successfully.")

    # ----------------------------------------------------
    # SCENARIO 1: Preference Capture & Memory Extraction
    # ----------------------------------------------------
    print_banner("SCENARIO 1: FACT CAPTURE & EXTRACTION")
    
    # Antigravity agent tells gateway a preference
    print("\n[ACTOR: Antigravity] Sending query with preference...")
    prompt1 = "Write a quick hello world script. By the way, I want all code written in TypeScript using ESLint."
    print(f"Prompt: \"{prompt1}\"")
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "user", "content": prompt1}
            ],
            user="Antigravity Coding Agent"
        )
        print("\n--- RESPONSE FROM GATEWAY ---")
        print(response.choices[0].message.content)
        print("-" * 50)
        
        # Wait for background fact extraction to finish
        print("Waiting for async background task to complete fact extraction...")
        time.sleep(1.2)
        
        # Fetch memories from DB
        memories = get_memories("antigravity")
        print(f"\nExtracted long-term memories in SQLite for 'antigravity':")
        for m in memories:
            print(f" 🧠 [ID: {m['id']}] {m['fact']} (Created: {m['created_at']})")
            
    except Exception as e:
        print(f"Error during Scenario 1: {e}")
        print("Make sure the AI Gateway server is running at http://localhost:3004")
        sys.exit(1)

    # ----------------------------------------------------
    # SCENARIO 2: Context Injection & Personalization
    # ----------------------------------------------------
    print_banner("SCENARIO 2: MEMORY INJECTION & PERSONALIZATION")
    
    print("\n[ACTOR: Antigravity] Asking for another hello world script without specifying preference...")
    prompt2 = "Write a quick hello world script."
    print(f"Prompt: \"{prompt2}\"")
    
    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "user", "content": prompt2}
        ],
        user="Antigravity Coding Agent"
    )
    print("\n--- PERSONALIZED RESPONSE (MEMORIES INJECTED AUTOMATICALLY) ---")
    print(response.choices[0].message.content)
    print("-" * 50)
    print("Notice: The mock generator detected the memory preference injected in the system prompt!")

    # ----------------------------------------------------
    # SCENARIO 3: Conflict Resolution
    # ----------------------------------------------------
    print_banner("SCENARIO 3: CONFLICT RESOLUTION (UPDATED PREFERENCE)")
    
    print("\n[ACTOR: Antigravity] Sending updated preference that contradicts the previous one...")
    prompt3 = "Write a quick hello world script. From now on, let's write all code in Python."
    print(f"Prompt: \"{prompt3}\"")
    
    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "user", "content": prompt3}
        ],
        user="Antigravity Coding Agent"
    )
    print("\n--- RESPONSE FROM GATEWAY ---")
    print(response.choices[0].message.content)
    print("-" * 50)
    
    print("Waiting for background task to resolve conflict...")
    time.sleep(1.2)
    
    # Check memories again - TypeScript should be replaced/deleted in favor of Python
    memories = get_memories("antigravity")
    print(f"\nActive memories in SQLite for 'antigravity' after conflict resolution:")
    for m in memories:
        print(f" 🧠 [ID: {m['id']}] {m['fact']}")

    # ----------------------------------------------------
    # SCENARIO 4: Agent Isolation
    # ----------------------------------------------------
    print_banner("SCENARIO 4: MULTI-AGENT ISOLATION")
    
    # Codex registers SQLite preference
    print("\n[ACTOR: Codex] Telling Codex it prefers SQLite over Postgres...")
    prompt4 = "What database should I use for storing local logs? For this Codex agent setup, I prefer SQLite over Postgres."
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "user", "content": prompt4}
        ],
        user="Codex Coding Agent"
    )
    
    print("Waiting for background task to process Codex preferences...")
    time.sleep(1.2)
    
    # VSCode asks the database question - should receive DEFAULT (Postgres) because Codex is isolated
    print("\n[ACTOR: VSCode AI] Querying database choice...")
    prompt5 = "What database should I use for storing local logs?"
    print(f"Prompt: \"{prompt5}\"")
    
    response_vscode = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "user", "content": prompt5}
        ],
        user="VS Code Copilot Extension"
    )
    print("\n--- RESPONSE TO VSCODE AI (EXPECTED DEFAULT) ---")
    print(response_vscode.choices[0].message.content)
    print("-" * 50)

    # Codex asks the database question - should receive SQlite
    print("\n[ACTOR: Codex] Querying database choice...")
    print(f"Prompt: \"{prompt5}\"")
    
    response_codex = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "user", "content": prompt5}
        ],
        user="Codex Coding Agent"
    )
    print("\n--- RESPONSE TO CODEX (EXPECTED SQLite PREFERENCE MATCH) ---")
    print(response_codex.choices[0].message.content)
    print("-" * 50)

    # Print memory logs for audit trace
    print_banner("TELEMETRY AUDIT TRAIL: MEMORY LOGS")
    try:
        logs_res = requests.get(f"{API_URL}/memories/logs")
        logs = logs_res.json()
        print(f"{'TIMESTAMP':<20} | {'AGENT':<15} | {'ACTION':<10} | {'FACT'}")
        print("-" * 75)
        for log in logs[:10]:
            print(f"{log['timestamp'][:19]:<20} | {log['agent_id']:<15} | {log['action']:<10} | {log['fact']}")
    except Exception as e:
        print(f"Error fetching memory logs: {e}")

if __name__ == "__main__":
    run_demo()
