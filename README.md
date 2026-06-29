# Centralized AI Gateway with Prompt Caching & Mem0 Agent Memory

A high-performance FastAPI-based **AI Gateway Proxy** designed to centralize LLM interactions, optimize costs through **prefix prompt caching**, dynamically route requests, and retain long-term personalization through a **Mem0-inspired agent memory layer**.

---

## 🚀 Key Features

*   **Prefix Prompt Caching**: SHA-256 hash lookup of static system/user context prefixes, short-circuiting calls to LLM providers for matching contexts. Reduces latency by **90%** (from ~1.5s to ~0.2s).
*   **Dynamic Model Routing**: Automatically Classifies request complexity (e.g. routing light summaries to `gpt-4o-mini` and complex coding bugs/refactors to `gpt-4o`).
*   **Mem0 Agent Memory**: Scopes long-term user preferences individually per agent (`antigravity`, `codex`, `vscode_agent`).
*   **Automatic Conflict Resolution**: Detects and resolves contradictory instructions in agent memory (e.g., swapping styling rules dynamically).
*   **Interactive Web Dashboard**: Real-time request animations, latency tracking, cache hit rate stats, cost savings graphs, and manual agent memory management controls.

---

## 🧠 How Caching Works

The LLM itself does not decide to hit the cache first. Cache checks happen at the **Gateway Proxy** level before forwarding the request to the network, and optionally at the **GPU Engine** level using KV caching:

### 1. Gateway Proxy Caching (SQLite Key-Value)
```mermaid
graph TD
    Client[Playground / Client Code] -->|POST /v1/chat/completions| GW[AI Gateway Proxy]
    
    subgraph AI Gateway
        GW -->|1. Hash static prefix| Check{Check SQLite database}
        Check -->|Found match!| Return[2a. Retrieve cached response from DB]
        Check -->|No match| Forward[2b. Forward request to OpenAI API]
    end
    
    Return -->|Fast response ~0.2s| Client
    Forward -->|Network call ~1.5s| Client
```

### 2. Full Request Pipeline
```mermaid
graph TD
    %% Define Styles
    classDef client fill:#e0f7fa,stroke:#0097a7,stroke-width:2px;
    classDef gateway fill:#ede7f6,stroke:#5e35b1,stroke-width:2px;
    classDef db fill:#fff3e0,stroke:#f57c00,stroke-width:2px;
    classDef success fill:#e8f5e9,stroke:#388e3c,stroke-width:2px;
    classDef fail fill:#ffebee,stroke:#d32f2f,stroke-width:2px;
    classDef engine fill:#f3e5f5,stroke:#8e24aa,stroke-width:2px;

    A[Client Request] -->|Payload: Static Prefix + Dynamic Query| B[AI Gateway Router]
    class A client;
    class B gateway;

    B -->|1. Extract Static Prefix| C[Generate SHA-256 Hash of Prefix]
    class C gateway;

    C -->|2. Query Cache Key| D{Key Exists in SQLite?}
    class D db;

    D -->|YES: Cache Hit| E[Fetch Cached KV Prefix Context]
    E -->|3. Append Dynamic Suffix Query| F[Route Suffix-Only Prompt to GPU Engine]
    F -->|4. Return Response| G[Mark Response: cache_status = HIT]
    class E success;
    class F engine;
    class G success;

    D -->|NO: Cache Miss| H[Process Full Prompt: Prefix + Suffix]
    H -->|3. Compute Inference on GPU| I[Return Response]
    I -->|4. Write Prefix Hash & KV to Cache DB| J[SQLite Table: cache_entries]
    J --> K[Mark Response: cache_status = MISS]
    class H fail;
    class I engine;
    class J db;
    class K fail;

    G --> L[Deliver response to Dashboard & Client]
    K --> L
    class L client;
```

---

## 🛠️ Setup & Running Instructions

### 1. Install Dependencies
Ensure the project's virtual environment has the required packages installed:
```bash
pip install fastapi uvicorn openai requests pydantic sqlite3 langfuse
```

### 2. Configure Environment Variables
If you want to use live OpenAI-based memory extraction, supply your API key:
```bash
export OPENAI_API_KEY="your-openai-api-key"
```
*(If no key is supplied, the Gateway automatically activates a fallback heuristic extractor to parse rules and manage preferences offline).*

### 3. Start the AI Gateway Server
Launch the gateway server using Uvicorn. By default, it runs on port `3004` to prevent port conflicts:
```bash
python3 main.py
```
*   **Web Dashboard URL**: [http://localhost:3004](http://localhost:3004)
*   **OpenAI-Compatible Endpoint**: `http://localhost:3004/v1`

---

## 🧪 Testing Caching & Memory

### Test 1: Programmatic Cache Demonstration
Run the test script to demonstrate prompt cache hits and latency reductions:
```bash
python3 client_demo.py
```
*   **First Turn**: Returns `MISS` (takes ~1.5s to generate response).
*   **Second Turn**: Returns `HIT` (takes ~0.2s using the cached response database, saving prompt tokens).

### Test 2: Programmatic Mem0 Memory Demonstration
Verify the long-term context retention, conflict resolution, and agent-level isolation (Antigravity, Codex, VSCode):
```bash
python3 client_memory_demo.py
```

### Test 3: Interactive Dashboard Testing
1.  Navigate to [http://localhost:3004](http://localhost:3004) in your browser.
2.  Choose an agent (e.g. **Antigravity Coding Agent**) from the Client dropdown.
3.  Choose a **Static Context Selection** template (fills in a large prefix block).
4.  Submit a query with a preference (e.g., *"Prefer SQLite for caching"*).
5.  Watch the flowchart animate the **`MISS`** path, write back feedback, and update your agent memory panel.
6.  Change the query text and submit again. See the flowchart switch to the **`HIT`** path instantly.
7.  Check the **"Mem0 Long-Term Agent Memory"** widget on the right sidebar to manage or delete extracted preferences.
