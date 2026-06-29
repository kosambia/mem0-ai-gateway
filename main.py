import os
import time
import json
import sqlite3
import hashlib
import re
import asyncio
import copy
from typing import List, Dict, Any, Optional
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Initialize FastAPI App
app = FastAPI(title="Centralized AI Gateway Router & Cache")


# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gateway.db")

# Initialize database
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Cache table storing cached KV state responses
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS kv_cache (
        prefix_hash TEXT PRIMARY KEY,
        cached_response TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # Logs table storing routing history
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS request_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        client TEXT,
        query_intent TEXT,
        routed_model TEXT,
        cache_status TEXT,
        latency REAL,
        input_tokens INTEGER,
        output_tokens INTEGER,
        cost REAL,
        prompt_text TEXT,
        response_text TEXT
    )
    """)
    conn.commit()
    conn.close()

init_db()

from memory_manager import MemoryManager
memory_manager = MemoryManager(DB_PATH)

# Langfuse Configuration
LANGFUSE_PUBLIC_KEY = os.environ.get("LANGFUSE_PUBLIC_KEY", "pk-lf-123456789")
LANGFUSE_SECRET_KEY = os.environ.get("LANGFUSE_SECRET_KEY", "sk-lf-123456789")
LANGFUSE_BASE_URL = os.environ.get("LANGFUSE_BASE_URL", "http://localhost:3001")

langfuse_client = None
try:
    from langfuse import Langfuse
    # Initialize Langfuse client if API keys are configured (or use placeholders)
    langfuse_client = Langfuse(
        public_key=LANGFUSE_PUBLIC_KEY,
        secret_key=LANGFUSE_SECRET_KEY,
        host=LANGFUSE_BASE_URL
    )
    print("Langfuse telemetry client initialized successfully.")
except Exception as e:
    print(f"Could not initialize Langfuse: {e}")

# Pricing models (per token)
PRICING = {
    "gpt-4o": {"input": 0.000005, "output": 0.000015, "type": "HEAVY"},
    "gpt-4o-mini": {"input": 0.00000015, "output": 0.0000006, "type": "LIGHT"}
}

# Heuristics for intent classification
CODE_KEYWORDS = re.compile(
    r"\b(code|error|bug|refactor|function|class|def|import|python|javascript|js|compile|exception|stacktrace|syntax|implement|unit test|db|sql)\b",
    re.IGNORECASE
)
SUMMARY_KEYWORDS = re.compile(
    r"\b(summary|summarize|explain|overview|general|what is|describe|list|bullets|tl;dr|translate)\b",
    re.IGNORECASE
)

def classify_intent(text: str) -> str:
    """Classifies user query into HEAVY (Code/Complex) or LIGHT (Summary/Simple)."""
    if CODE_KEYWORDS.search(text):
        return "Code/Heavy"
    elif SUMMARY_KEYWORDS.search(text):
        return "Summary/Light"
    
    # Heuristic based on complexity: code snippets usually contain structural characters
    structural_char_count = text.count("{") + text.count("}") + text.count("[") + text.count("]") + text.count("def ") + text.count("import ")
    if structural_char_count >= 2 or len(text) > 400:
        return "Code/Heavy"
    
    return "Summary/Light"

def estimate_tokens(text: str) -> int:
    """Rough estimate of tokens (1 token ≈ 4 characters)."""
    return max(1, len(text) // 4)

def log_request(client, query_intent, routed_model, cache_status, latency, input_tokens, output_tokens, cost, prompt, response):
    """Log the request details to local SQLite database and push to Langfuse if available."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
        INSERT INTO request_logs 
        (client, query_intent, routed_model, cache_status, latency, input_tokens, output_tokens, cost, prompt_text, response_text)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (client, query_intent, routed_model, cache_status, latency, input_tokens, output_tokens, cost, prompt, response))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Error logging to SQLite: {e}")

    # Log to Langfuse
    if langfuse_client:
        try:
            # Create a Langfuse trace
            trace = langfuse_client.trace(
                name="ai-gateway-routing",
                user_id=client,
                metadata={
                    "query_intent": query_intent,
                    "cache_status": cache_status,
                    "routed_model": routed_model,
                    "latency_seconds": latency,
                    "cost_usd": cost
                },
                tags=[cache_status, query_intent.split("/")[1]]
            )
            # Create a generation event
            trace.generation(
                name="chat-completion",
                model=routed_model,
                model_parameters={"temperature": 0.7},
                input=prompt,
                output=response,
                usage={
                    "prompt_tokens": input_tokens,
                    "completion_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens
                }
            )
            # Flush changes asynchronously
            langfuse_client.flush()
        except Exception as e:
            print(f"Error pushing to Langfuse trace: {e}")

@app.post("/v1/chat/completions")
async def chat_completions(request: Request, background_tasks: BackgroundTasks):
    """OpenAI-compatible Chat Completions endpoint with dynamic routing, prefix caching, and Mem0 long-term memory."""
    body = await request.json()
    messages = body.get("messages", [])
    
    if not messages:
        raise HTTPException(status_code=400, detail="Messages array cannot be empty")

    client_name = body.get("user", "Custom Python Agent")
    # Identify client based on headers or prompt signature if available
    user_agent = request.headers.get("user-agent", "").lower()
    if "vscode" in user_agent or "copilot" in user_agent:
        client_name = "VS Code Copilot Extension"

    # Deep copy original messages for memory extraction task (avoids self-injecting memory loops)
    original_messages = copy.deepcopy(messages)

    # Detect Agent ID for memory scoping
    agent_id = "default"
    user_lower = client_name.lower()
    if "antigravity" in user_lower:
        agent_id = "antigravity"
    elif "codex" in user_lower:
        agent_id = "codex"
    elif "vscode" in user_lower or "copilot" in user_lower:
        agent_id = "vscode_agent"

    # Retrieve and inject memories for the agent
    memories = memory_manager.get_memories(agent_id)
    if memories:
        memory_context = "\n".join([f"- {m['fact']}" for m in memories])
        memory_prompt = (
            f"[MEM0 LONG-TERM MEMORY retrieved for agent '{agent_id}']\n"
            f"{memory_context}\n"
            f"[END OF MEM0 MEMORY]"
        )
        
        # Prepend to the first system message if it exists, or insert new one
        system_idx = -1
        for idx, msg in enumerate(messages):
            if msg.get("role") == "system":
                system_idx = idx
                break
        
        if system_idx != -1:
            original_content = messages[system_idx]["content"]
            messages[system_idx]["content"] = f"{memory_prompt}\n\n{original_content}"
        else:
            messages.insert(0, {"role": "system", "content": memory_prompt})


    # Separate Prefix (static codebase context) from Suffix (dynamic query)
    if len(messages) > 1:
        prefix_messages = messages[:-1]
        suffix_message = messages[-1]
    else:
        # Split single message if it is very long
        content = messages[0]["content"]
        if len(content) > 600:
            prefix_messages = [{"role": "system", "content": content[:-200]}]
            suffix_message = {"role": "user", "content": content[-200:]}
        else:
            prefix_messages = []
            suffix_message = messages[0]

    # Analyze Intent of the dynamic query
    query_text = suffix_message.get("content", "")
    query_intent = classify_intent(query_text)
    
    # Dynamic Model Routing Decision
    if "Heavy" in query_intent:
        routed_model = "gpt-4o"
    else:
        routed_model = "gpt-4o-mini"

    # Compute Prefix Hash for Hashing Check
    prefix_str = json.dumps(prefix_messages, sort_keys=True) if prefix_messages else ""
    
    cache_status = "MISS"
    cached_response_text = ""
    prefix_hash = ""
    
    if prefix_str:
        prefix_hash = hashlib.sha256(prefix_str.encode("utf-8")).hexdigest()
        
        # Check SQLite cache
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("SELECT cached_response FROM kv_cache WHERE prefix_hash = ?", (prefix_hash,))
            row = cursor.fetchone()
            conn.close()
            if row:
                cache_status = "HIT"
                cached_response_text = row[0]
        except Exception as e:
            print(f"Error checking KV cache: {e}")

    start_time = time.time()
    
    # Calculate tokens
    prefix_tokens = estimate_tokens(prefix_str) if prefix_str else 0
    suffix_tokens = estimate_tokens(query_text)
    
    # Generate completion response (Simulated / Mock Mode)
    # Check if query text asks specific memory questions to tailor mock response
    has_sqlite_pref = any("sqlite over postgres" in m["fact"].lower() for m in memories)
    has_dotenv_pref = any("python-dotenv" in m["fact"].lower() for m in memories)
    has_ts_pref = any("typescript" in m["fact"].lower() for m in memories)

    is_db_query = any(k in query_text.lower() for k in ["database should i use", "db should i use", "store local logs", "storing local logs"])
    is_hello_query = any(k in query_text.lower() for k in ["hello world script", "hello world"])
    is_config_query = any(k in query_text.lower() for k in ["load my configurations", "load configurations", "best way to load config"])

    if cache_status == "HIT":
        # Cache Hit: Turn 2 fast load
        # Delay simulates 95% latency reduction (~0.2s)
        await asyncio.sleep(0.2)
        
        if is_db_query:
            if has_sqlite_pref:
                response_text = f"[Cache Hit - Routed to LIGHT Model: gpt-4o-mini]\n\nBased on your configuration preferences (retrieved from Mem0 long-term memory for '{agent_id}'):\n- Memory: User prefers SQLite over Postgres.\n\nYou should use SQLite for storing local logs."
            else:
                response_text = f"[Cache Hit - Routed to LIGHT Model: gpt-4o-mini]\n\nFor storing local logs, it is recommended to use PostgreSQL as defined in your connection_pool.py configuration."
        elif is_hello_query:
            if has_ts_pref:
                response_text = f"[Cache Hit - Routed to HEAVY Model: gpt-4o]\n\nHere is your Hello World script in TypeScript following ESLint guidelines (retrieved from Mem0 memory):\n\n```typescript\nconst greet = (msg: string = 'Hello World'): void => {{\n  console.log(msg);\n}};\ngreet();\n```"
            else:
                response_text = f"[Cache Hit - Routed to HEAVY Model: gpt-4o]\n\nHere is a simple Hello World script in Python:\n\n```python\nprint(\"Hello, World!\")\n```"
        elif is_config_query:
            if has_dotenv_pref:
                response_text = f"[Cache Hit - Routed to LIGHT Model: gpt-4o-mini]\n\nBased on your profile settings (retrieved from Mem0 memory):\n- Memory: User prefers python-dotenv for handling configuration files.\n\nThe best way is to load it using python-dotenv."
            else:
                response_text = f"[Cache Hit - Routed to LIGHT Model: gpt-4o-mini]\n\nTo load configurations, you should parse parameters from standard command line arguments."
        else:
            # Formulate response based on model and intent
            if routed_model == "gpt-4o-mini":
                response_text = f"[Cache Hit - Routed to LIGHT Model: gpt-4o-mini]\n\nBased on the cached context, here is the summary of your request:\n- The codebase is structured correctly with clean boundaries.\n- The query was successfully answered in 0.2s."
            else:
                response_text = f"[Cache Hit - Routed to HEAVY Model: gpt-4o]\n\nProcessing code analysis with cached KV states:\n- Target file matches expectations.\n- No syntax issues found."
            
        output_tokens = estimate_tokens(response_text)
        
        # Cost Calculation with 90% caching discount on Prefix Tokens
        pricing = PRICING[routed_model]
        cost = (prefix_tokens * pricing["input"] * 0.1) + (suffix_tokens * pricing["input"]) + (output_tokens * pricing["output"])
        
    else:
        # Cache Miss: Turn 1 full prompt computation
        # Delay simulates full prompt computation (~1.5s)
        await asyncio.sleep(1.5)
        
        if is_db_query:
            if has_sqlite_pref:
                response_text = f"[Cache Miss - Routed to LIGHT Model: gpt-4o-mini]\n\nBased on your configuration preferences (retrieved from Mem0 long-term memory for '{agent_id}'):\n- Memory: User prefers SQLite over Postgres.\n\nYou should use SQLite for storing local logs. It matches your project's light caching layer architecture perfectly."
            else:
                response_text = f"[Cache Miss - Routed to LIGHT Model: gpt-4o-mini]\n\nFor storing local logs, it is recommended to use PostgreSQL as defined in your connection_pool.py configuration."
        elif is_hello_query:
            if has_ts_pref:
                response_text = f"[Cache Miss - Routed to HEAVY Model: gpt-4o]\n\nHere is your Hello World script in TypeScript following ESLint guidelines (retrieved from Mem0 memory):\n\n```typescript\n// eslint-disable-next-line no-console\nconst greet = (msg: string = 'Hello World'): void => {{\n  console.log(msg);\n}};\ngreet();\n```"
            else:
                response_text = f"[Cache Miss - Routed to HEAVY Model: gpt-4o]\n\nHere is a simple Hello World script in Python:\n\n```python\ndef main():\n    print(\"Hello, World!\")\n\nif __name__ == '__main__':\n    main()\n```"
        elif is_config_query:
            if has_dotenv_pref:
                response_text = f"[Cache Miss - Routed to LIGHT Model: gpt-4o-mini]\n\nBased on your profile settings (retrieved from Mem0 memory for '{agent_id}'):\n- Memory: User prefers python-dotenv for handling configuration files.\n\nThe best way is to load it using python-dotenv:\n```python\nfrom dotenv import load_dotenv\nimport os\nload_dotenv()\ndb_host = os.getenv('DB_HOST')\n```"
            else:
                response_text = f"[Cache Miss - Routed to LIGHT Model: gpt-4o-mini]\n\nTo load configurations, you should parse parameters from standard command line arguments or use configparser with ini files."
        else:
            if routed_model == "gpt-4o":
                if "# FIX" in prefix_str:
                    response_text = f"[Cache Miss - Routed to HEAVY Model: gpt-4o]\n\nAnalyzing the full 10k token codebase context...\nNo bugs found! The DatabaseConnectionPool class is now correctly closing cursors and releasing connections back to the pool in try/finally blocks."
                else:
                    response_text = f"[Cache Miss - Routed to HEAVY Model: gpt-4o]\n\nAnalyzing the full 10k token codebase context...\nFound 1 potential bug: The database cursor is not closed on line 42 of the connection pool handler. Please wrap it in a try-finally block."
            else:
                response_text = f"[Cache Miss - Routed to LIGHT Model: gpt-4o-mini]\n\nParsing context from scratch...\nSummary: The document outlines a centralized microservice design pattern using prefix memory caching."
            
        output_tokens = estimate_tokens(response_text)
        
        # Cost Calculation: Full token cost
        pricing = PRICING[routed_model]
        cost = ((prefix_tokens + suffix_tokens) * pricing["input"]) + (output_tokens * pricing["output"])
        
        # Save prefix cache entry
        if prefix_hash:
            try:
                conn = sqlite3.connect(DB_PATH)
                cursor = conn.cursor()
                cursor.execute("INSERT OR REPLACE INTO kv_cache (prefix_hash, cached_response) VALUES (?, ?)", (prefix_hash, response_text))
                conn.commit()
                conn.close()
            except Exception as e:
                print(f"Error saving to KV cache: {e}")

    latency = time.time() - start_time
    total_input_tokens = prefix_tokens + suffix_tokens
    
    # Log details
    log_request(
        client=client_name,
        query_intent=query_intent,
        routed_model=routed_model,
        cache_status=cache_status,
        latency=latency,
        input_tokens=total_input_tokens,
        output_tokens=output_tokens,
        cost=cost,
        prompt=f"{prefix_str}\n\n[Query]: {query_text}",
        response=response_text
    )
    
    # Return standard OpenAI completions payload structure
    response_payload = {
        "id": f"chatcmpl-{prefix_hash[:8] if prefix_hash else 'nogateway'}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": routed_model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": response_text
                },
                "finish_reason": "stop"
            }
        ],
        "usage": {
            "prompt_tokens": total_input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": total_input_tokens + output_tokens
        },
        "system_fingerprint": "fp_ai_gateway",
        # Custom headers in payload to help clients debug
        "gateway_metadata": {
            "query_intent": query_intent,
            "cache_status": cache_status,
            "latency": round(latency, 3),
            "cost_usd": round(cost, 6)
        }
    }
    
    # Register background task to extract facts & update memories
    background_tasks.add_task(
        memory_manager.extract_and_update_memory,
        agent_id=agent_id,
        messages=original_messages,
        response_text=response_text
    )
    
    return JSONResponse(content=response_payload)

@app.get("/api/logs")
def get_logs():
    """Fetch request logs for the dashboard."""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM request_logs ORDER BY timestamp DESC LIMIT 50")
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]
    except Exception as e:
        return {"error": str(e)}

@app.get("/api/stats")
def get_stats():
    """Fetch cumulative stats for the dashboard."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        
        # General counts
        cursor.execute("SELECT COUNT(*), AVG(latency), SUM(cost) FROM request_logs")
        total_reqs, avg_lat, total_cost = cursor.fetchone()
        
        # Cache hits
        cursor.execute("SELECT COUNT(*) FROM request_logs WHERE cache_status = 'HIT'")
        hits = cursor.fetchone()[0]
        
        # Cache hit vs miss latency
        cursor.execute("SELECT AVG(latency) FROM request_logs WHERE cache_status = 'HIT'")
        hit_lat = cursor.fetchone()[0] or 0.2
        
        cursor.execute("SELECT AVG(latency) FROM request_logs WHERE cache_status = 'MISS'")
        miss_lat = cursor.fetchone()[0] or 1.5
        
        # Estimated cost if all requests defaulted to HEAVY model (gpt-4o) with NO caching
        # Formula: (total_input_tokens * heavy_input_rate) + (total_output_tokens * heavy_output_rate)
        cursor.execute("SELECT SUM(input_tokens), SUM(output_tokens) FROM request_logs")
        total_in, total_out = cursor.fetchone()
        
        conn.close()
        
        total_reqs = total_reqs or 0
        avg_lat = avg_lat or 0
        total_cost = total_cost or 0
        
        heavy_in = total_in or 0
        heavy_out = total_out or 0
        default_cost = (heavy_in * PRICING["gpt-4o"]["input"]) + (heavy_out * PRICING["gpt-4o"]["output"])
        
        # Net savings
        net_saved = max(0.0, default_cost - total_cost)
        
        hit_rate = (hits / total_reqs * 100) if total_reqs > 0 else 0
        
        return {
            "total_requests": total_reqs,
            "average_latency": round(avg_lat, 3),
            "total_cost": round(total_cost, 6),
            "default_cost": round(default_cost, 6),
            "net_saved": round(net_saved, 6),
            "cache_hits": hits,
            "cache_hit_rate": round(hit_rate, 1),
            "hit_latency": round(hit_lat, 3),
            "miss_latency": round(miss_lat, 3)
        }
    except Exception as e:
        return {"error": str(e)}

@app.post("/api/clear-cache")
def clear_cache():
    """Clear both KV cache, request logs, and agent memories."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM kv_cache")
        cursor.execute("DELETE FROM request_logs")
        cursor.execute("DELETE FROM agent_memories")
        cursor.execute("DELETE FROM memory_logs")
        conn.commit()
        conn.close()
        return {"status": "success", "message": "Cache, logs, and memories cleared."}
    except Exception as e:
        return {"error": str(e)}

# Memory API Endpoints
class MemoryCreatePayload(BaseModel):
    agent_id: str
    fact: str
    user_id: Optional[str] = "default"
    session_id: Optional[str] = "default"

class MemoryClearPayload(BaseModel):
    agent_id: str

@app.get("/api/memories")
def get_memories(agent_id: Optional[str] = None):
    """Fetch memories, optionally filtered by agent_id."""
    if agent_id and agent_id != "all":
        return memory_manager.get_memories(agent_id)
    return memory_manager.get_all_memories()

@app.post("/api/memories")
def add_memory(payload: MemoryCreatePayload):
    """Manually add a memory fact."""
    memory_id = memory_manager.add_memory(
        agent_id=payload.agent_id,
        fact=payload.fact,
        user_id=payload.user_id,
        session_id=payload.session_id
    )
    if memory_id != -1:
        return {"status": "success", "id": memory_id}
    raise HTTPException(status_code=500, detail="Failed to add memory fact")

@app.delete("/api/memories/{memory_id}")
def delete_memory(memory_id: int):
    """Delete a specific memory fact."""
    success = memory_manager.delete_memory(memory_id)
    if success:
        return {"status": "success"}
    raise HTTPException(status_code=404, detail="Memory fact not found")

@app.post("/api/memories/clear")
def clear_memories(payload: MemoryClearPayload):
    """Clear all memories for a specific agent."""
    success = memory_manager.clear_memories(payload.agent_id)
    if success:
        return {"status": "success"}
    raise HTTPException(status_code=500, detail="Failed to clear memories")

@app.get("/api/memories/logs")
def get_memory_logs():
    """Retrieve memory logs for the dashboard telemetry."""
    return memory_manager.get_memory_logs()


# Serve static files from dashboard public directory
public_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")
if os.path.exists(public_dir):
    app.mount("/", StaticFiles(directory=public_dir, html=True), name="public")
else:
    @app.get("/")
    def read_root():
        return {"message": "AI Gateway Router online. Please set up the public UI directory to view the dashboard."}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=3004, reload=True)
