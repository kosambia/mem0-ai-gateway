// State variables
let latencyChart = null;
let costChart = null;

// Mock context contents to simulate token loading
const MOCK_CONTEXTS = {
  codebase: `
    # DATABASE CONNECTIONS MANAGER (v2.1.4)
    # File: connection_pool.py
    import os
    import pg
    import logging
    
    class DatabaseConnectionPool:
        def __init__(self, size=10):
            self.host = os.environ.get("DB_HOST", "127.0.0.1")
            self.port = int(os.environ.get("DB_PORT", 5435))
            self.user = os.environ.get("DB_USER", "postgres")
            self.pool_size = size
            self.pool = []
            self.init_connections()
            
        def init_connections(self):
            logging.info(f"Initializing connection pool of size {self.pool_size}")
            for _ in range(self.pool_size):
                conn = pg.connect(host=self.host, port=self.port, user=self.user)
                self.pool.append(conn)
                
        def get_connection(self):
            if not self.pool:
                raise Exception("Out of database connections")
            return self.pool.pop(0)
            
        def release_connection(self, conn):
            self.pool.append(conn)
            
        # BUG HERE: This query execution function opens a cursor but never closes it.
        # It will cause connection leaks over time!
        def execute_query(self, query):
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute(query)
            result = cursor.fetchall()
            # missing: cursor.close() and releasing connection!
            return result
  `.repeat(40), // Large codebase context
  docs: `
    # AI FINOPS ARCHITECTURE SPECIFICATION
    This document outlines the standard for tracking, optimizing, and projecting costs of LLM API executions.
    - All services MUST report tokens to Langfuse.
    - Models should be routed dynamically based on prompt requirements.
    - Caching layers must be enabled for large system prompts.
    - Target latency for cache hits is less than 200ms.
    - Cache misses are acceptable for cold starts.
  `.repeat(100), // Massive internal doc
  empty: ""
};

// Preset queries
const MOCK_QUERIES = {
  Q1: "Q1: Find the error in execute_query. Be concise.",
  Q2: "Q2: Summarize the file contents. Be concise."
};

// DOM Elements
const playgroundForm = document.getElementById("playground-form");
const clientSelect = document.getElementById("client-select");
const prefixSelect = document.getElementById("prefix-select");
const querySelect = document.getElementById("query-select");
const customQueryGroup = document.getElementById("custom-query-group");
const customQueryText = document.getElementById("custom-query-text");
const submitBtn = document.getElementById("submit-btn");
const clearCacheBtn = document.getElementById("clear-cache-btn");

const flowCacheBadge = document.getElementById("flow-cache-badge");
const flowModelBadge = document.getElementById("flow-model-badge");
const textIntentStatus = document.getElementById("text-intent-status");
const textGpuStatus = document.getElementById("text-gpu-status");

const statHitRate = document.getElementById("stat-hit-rate");
const statSavings = document.getElementById("stat-savings");
const statRequests = document.getElementById("stat-requests");
const logsTableBody = document.querySelector("#logs-table tbody");

const detailsModal = document.getElementById("details-modal");
const modalPrompt = document.getElementById("modal-prompt");
const modalResponse = document.getElementById("modal-response");
const closeModalBtn = document.getElementById("close-modal-btn");

// Mem0 Memory DOM Elements
const memoryListContainer = document.getElementById("memory-list-container");
const addMemoryBtn = document.getElementById("add-memory-btn");
const addMemoryModal = document.getElementById("add-memory-modal");
const addMemoryForm = document.getElementById("add-memory-form");
const closeMemoryModalBtn = document.getElementById("close-memory-modal-btn");
const memoryAgentSelect = document.getElementById("memory-agent-select");
const memoryFactInput = document.getElementById("memory-fact-input");
const clearMemoriesBtn = document.getElementById("clear-memories-btn");

// Initial Setup
document.addEventListener("DOMContentLoaded", () => {
  lucide.createIcons();
  initCharts();
  fetchData();
  
  // Custom query toggling
  querySelect.addEventListener("change", () => {
    if (querySelect.value === "custom") {
      customQueryGroup.classList.remove("hidden");
    } else {
      customQueryGroup.classList.add("hidden");
    }
  });

  // Form Submit
  playgroundForm.addEventListener("submit", handlePlaygroundSubmit);

  // Clear cache action
  clearCacheBtn.addEventListener("click", handleClearCache);

  // Close modal
  closeModalBtn.addEventListener("click", () => {
    detailsModal.classList.remove("open");
  });

  // Modal click out to close
  window.addEventListener("click", (e) => {
    if (e.target === detailsModal) {
      detailsModal.classList.remove("open");
    }
  });

  // Mem0 Memory Listeners
  if (addMemoryBtn) {
    addMemoryBtn.addEventListener("click", () => {
      addMemoryModal.classList.add("open");
    });
  }

  if (closeMemoryModalBtn) {
    closeMemoryModalBtn.addEventListener("click", () => {
      addMemoryModal.classList.remove("open");
      addMemoryForm.reset();
    });
  }

  window.addEventListener("click", (e) => {
    if (e.target === addMemoryModal) {
      addMemoryModal.classList.remove("open");
      addMemoryForm.reset();
    }
  });

  if (addMemoryForm) {
    addMemoryForm.addEventListener("submit", handleAddMemorySubmit);
  }

  if (clearMemoriesBtn) {
    clearMemoriesBtn.addEventListener("click", handleClearMemories);
  }

  // Memory tab filtering
  document.querySelectorAll(".memory-filter .filter-tab").forEach(tab => {
    tab.addEventListener("click", (e) => {
      document.querySelectorAll(".memory-filter .filter-tab").forEach(t => t.classList.remove("active"));
      tab.classList.add("active");
      const agent = tab.getAttribute("data-agent");
      fetchMemories(agent);
    });
  });

  // Initial fetch of memories
  fetchMemories("all");
});

// Initialize Charts
function initCharts() {
  // Latency Chart
  const ctxLatency = document.getElementById("latencyChart").getContext("2d");
  latencyChart = new Chart(ctxLatency, {
    type: "bar",
    data: {
      labels: ["Cache Miss (Cold)", "Cache Hit (Warm)"],
      datasets: [{
        label: "Latency (seconds)",
        data: [1.5, 0.2],
        backgroundColor: ["rgba(244, 63, 94, 0.6)", "rgba(16, 185, 129, 0.6)"],
        borderColor: ["#f43f5e", "#10b981"],
        borderWidth: 1
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        title: {
          display: true,
          text: "Latency Analysis",
          color: "#94a3b8",
          font: { family: "Outfit", size: 12 }
        }
      },
      scales: {
        y: {
          ticks: { color: "#64748b" },
          grid: { color: "rgba(255,255,255,0.03)" },
          title: { display: true, text: "Seconds", color: "#64748b" }
        },
        x: {
          ticks: { color: "#64748b" },
          grid: { color: "rgba(255,255,255,0.03)" }
        }
      }
    }
  });

  // Cumulative Cost Chart
  const ctxCost = document.getElementById("costChart").getContext("2d");
  costChart = new Chart(ctxCost, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "Unoptimized (All GPT-4)",
          data: [],
          borderColor: "#f43f5e",
          backgroundColor: "rgba(244, 63, 94, 0.1)",
          fill: true,
          tension: 0.2
        },
        {
          label: "Gateway (Dynamic Routing + Cache)",
          data: [],
          borderColor: "#10b981",
          backgroundColor: "rgba(16, 185, 129, 0.1)",
          fill: true,
          tension: 0.2
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          labels: { color: "#94a3b8", font: { size: 9 } }
        },
        title: {
          display: true,
          text: "Cumulative Cost Projection ($)",
          color: "#94a3b8",
          font: { family: "Outfit", size: 12 }
        }
      },
      scales: {
        y: {
          ticks: { color: "#64748b" },
          grid: { color: "rgba(255,255,255,0.03)" },
          title: { display: true, text: "Cost in USD", color: "#64748b" }
        },
        x: {
          ticks: { display: false },
          grid: { display: false }
        }
      }
    }
  });
}

// Fetch stats and logs from API
async function fetchData() {
  try {
    const [resLogs, resStats] = await Promise.all([
      fetch("/api/logs"),
      fetch("/api/stats")
    ]);
    
    const logs = await resLogs.json();
    const stats = await resStats.json();
    
    updateStatsUI(stats);
    updateLogsUI(logs);
    updateCharts(logs, stats);
  } catch (err) {
    console.error("Error fetching gateway data:", err);
  }
}

// Update UI stats indicators
function updateStatsUI(stats) {
  if (stats.error) return;
  statHitRate.innerText = `${stats.cache_hit_rate}%`;
  statSavings.innerText = `$${stats.net_saved.toFixed(4)}`;
  statRequests.innerText = stats.total_requests;
}

// Update Logs Table
function updateLogsUI(logs) {
  if (logs.error || !logs.length) {
    logsTableBody.innerHTML = `
      <tr>
        <td colspan="10" class="text-center text-muted">No request logs captured. Fire prompts in the playground above.</td>
      </tr>
    `;
    return;
  }
  
  logsTableBody.innerHTML = "";
  logs.forEach(log => {
    const date = new Date(log.timestamp).toLocaleTimeString();
    const cacheBadge = log.cache_status === "HIT" ? 
      `<span class="badge badge-hit">HIT</span>` : 
      `<span class="badge badge-miss">MISS</span>`;
      
    const modelBadge = log.routed_model === "gpt-4o" ?
      `<span class="badge badge-heavy">gpt-4o (Heavy)</span>` :
      `<span class="badge badge-light">gpt-4o-mini (Light)</span>`;
      
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${date}</td>
      <td class="text-sub font-semibold">${log.client}</td>
      <td>${log.query_intent}</td>
      <td>${modelBadge}</td>
      <td>${cacheBadge}</td>
      <td>${log.input_tokens}</td>
      <td class="text-sub">${log.response_text.substring(0, 45)}...</td>
      <td class="font-semibold">${log.latency.toFixed(2)}s</td>
      <td>$${log.cost.toFixed(6)}</td>
      <td>
        <button type="button" class="btn btn-secondary btn-small view-details" data-id="${log.id}">
          Inspect
        </button>
      </td>
    `;
    
    // Add click handler to inspect
    tr.querySelector(".view-details").addEventListener("click", (e) => {
      e.preventDefault();
      showDetails(log);
    });
    
    logsTableBody.appendChild(tr);
  });
}

// Show logs details modal
function showDetails(log) {
  modalPrompt.innerText = log.prompt_text;
  modalResponse.innerText = log.response_text;
  detailsModal.classList.add("open");
}

// Update Charts
function updateCharts(logs, stats) {
  if (stats.error) return;
  
  // Latency Chart updates
  latencyChart.data.datasets[0].data = [stats.miss_latency, stats.hit_latency];
  latencyChart.update();

  // Cost Chart updates
  if (!logs || !logs.length) {
    costChart.data.labels = [];
    costChart.data.datasets[0].data = [];
    costChart.data.datasets[1].data = [];
    costChart.update();
    return;
  }
  
  // Calculate cumulative points going forward in chronological order (reverse the list)
  const reversedLogs = [...logs].reverse();
  const labels = [];
  const defaultCosts = [];
  const actualCosts = [];
  
  let cumDefault = 0;
  let cumActual = 0;
  
  // Pricing parameters for cost projection
  const pricingHeavy = { input: 0.000005, output: 0.000015 };

  reversedLogs.forEach((log, index) => {
    labels.push(index + 1);
    
    // Default Cost: input_tokens * heavy_input + output_tokens * heavy_output
    // (Rough tokens calculation, we estimate from character size if tokens is missing, but here SQLite logs have them)
    const inTokens = log.input_tokens || 0;
    const outTokens = log.output_tokens || 0;
    const costDefault = (inTokens * pricingHeavy.input) + (outTokens * pricingHeavy.output);
    
    cumDefault += costDefault;
    cumActual += log.cost || 0;
    
    defaultCosts.push(cumDefault);
    actualCosts.push(cumActual);
  });
  
  costChart.data.labels = labels;
  costChart.data.datasets[0].data = defaultCosts;
  costChart.data.datasets[1].data = actualCosts;
  costChart.update();
}

// Handle Form Submission
async function handlePlaygroundSubmit(e) {
  e.preventDefault();
  
  submitBtn.disabled = true;
  submitBtn.innerHTML = `<i data-lucide="loader" class="animate-spin"></i> Router processing...`;
  lucide.createIcons();
  
  const clientName = clientSelect.value;
  const prefixKey = prefixSelect.value;
  
  let queryText = "";
  if (querySelect.value === "custom") {
    queryText = customQueryText.value;
  } else {
    queryText = MOCK_QUERIES[querySelect.value];
  }
  
  const prefixContent = MOCK_CONTEXTS[prefixKey];
  
  // Formulate Messages
  const messages = [];
  if (prefixContent) {
    messages.push({ role: "system", content: "You are a professional AI Assistant." });
    messages.push({ role: "user", content: prefixContent });
  }
  messages.push({ role: "user", content: queryText });

  // Reset SVG elements to idle
  resetSvgStyles();

  try {
    // Determine expected outcome beforehand to time the animations
    // (Classify client-side to synchronize flowchart animation steps)
    const isCode = /\b(code|error|bug|refactor|function|class|def|import|python|javascript|js|compile|exception|stacktrace|syntax|implement|unit test|db|sql)\b/i.test(queryText) || queryText.length > 400;
    const isPrefix = !!prefixContent;
    
    // We poll API or cache status. For animation timing:
    // If it's cached (already executed in session), it will be a HIT, taking ~0.2s.
    // If it's a first time query, it will be a MISS, taking ~1.5s.
    
    // Start Animation Sequence
    triggerFlowAnimation(clientName, isCode ? "Code/Heavy" : "Summary/Light", isPrefix);

    const response = await fetch("/v1/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: messages,
        user: clientName
      })
    });
    
    const data = await response.json();
    
    // Conclude animation based on actual response
    const cacheStatus = data.gateway_metadata.cache_status;
    const routedModel = data.model;
    
    // Render the final nodes on flowchart
    completeFlowAnimation(cacheStatus, routedModel, clientName);
    
    // Refresh Stats & Logs
    await fetchData();

    // Refresh memory display based on currently selected filter tab
    const activeTab = document.querySelector(".memory-filter .filter-tab.active");
    const activeAgent = activeTab ? activeTab.getAttribute("data-agent") : "all";
    setTimeout(() => {
      fetchMemories(activeAgent);
    }, 300);


  } catch (err) {
    console.error("Error calling gateway:", err);
  } finally {
    submitBtn.disabled = false;
    submitBtn.innerHTML = `<i data-lucide="play"></i> Execute Prompt through Gateway`;
    lucide.createIcons();
  }
}

// Clear Cache & Logs
async function handleClearCache() {
  if (!confirm("Are you sure you want to clear the KV Cache and Request Telemetry Logs?")) return;
  
  try {
    const response = await fetch("/api/clear-cache", { method: "POST" });
    const data = await response.json();
    alert(data.message);
    resetSvgStyles();
    fetchData();
  } catch (err) {
    console.error("Error clearing cache:", err);
  }
}

// SVG Animation Logic
function triggerFlowAnimation(client, intent, hasPrefix) {
  // 1. Highlight Client Source Node
  const clientNode = client === "VS Code Copilot Extension" ? "node-vscode" : "node-python-agent";
  document.getElementById(clientNode).querySelector(".active-overlay").style.opacity = 1;
  document.getElementById(clientNode).classList.add("glow-primary");

  // 2. Animate client to proxy path
  const clientPath = client === "VS Code Copilot Extension" ? "line-vscode-proxy" : "line-python-proxy";
  document.getElementById(clientPath).classList.add("line-active-primary");

  // 3. Flow to Router Proxy
  setTimeout(() => {
    document.getElementById("node-proxy").querySelector(".active-overlay").style.opacity = 1;
    document.getElementById("node-proxy").classList.add("glow-success");
    document.getElementById("line-proxy-routing").classList.add("line-active");
  }, 200);

  // 4. Intent Classification
  setTimeout(() => {
    const routingNode = document.getElementById("node-routing-logic");
    routingNode.querySelector(".active-overlay").style.opacity = 1;
    routingNode.classList.add("glow-success");
    
    textIntentStatus.innerText = `Analyzing Intent ➔ Query matches: ${intent}`;
    
    // Route Path A (Heavy) vs Path B (Light)
    if (intent.includes("Heavy")) {
      document.getElementById("line-routing-heavy").classList.add("line-active-purple");
      document.getElementById("node-model-heavy").querySelector(".active-overlay").style.opacity = 1;
      document.getElementById("node-model-heavy").classList.add("glow-purple");
    } else {
      document.getElementById("line-routing-light").classList.add("line-active-purple");
      document.getElementById("node-model-light").querySelector(".active-overlay").style.opacity = 1;
      document.getElementById("node-model-light").classList.add("glow-purple");
    }
  }, 450);

  // 5. Down to Inference Layer
  setTimeout(() => {
    document.getElementById("line-payload-down").classList.add("line-active");
    document.getElementById("node-hashing-check").querySelector(".active-overlay").style.opacity = 1;
    document.getElementById("node-hashing-check").classList.add("glow-warning");
  }, 750);
}

function completeFlowAnimation(cacheStatus, routedModel, client) {
  // Update badges
  flowCacheBadge.innerText = cacheStatus;
  flowCacheBadge.className = `flow-badge cache-badge ${cacheStatus === "HIT" ? "badge-hit" : "badge-miss"}`;
  
  flowModelBadge.innerText = routedModel;
  flowModelBadge.className = `flow-badge model-badge ${routedModel === "gpt-4o" ? "badge-heavy" : "badge-light"}`;

  // Complete paths
  if (cacheStatus === "HIT") {
    // Cache Hit path (Hashing Check ➔ KV Cache ➔ Inference GPU)
    document.getElementById("line-hash-cache").classList.add("line-active-warning");
    document.getElementById("node-kv-cache").querySelector(".active-overlay").style.opacity = 1;
    document.getElementById("node-kv-cache").classList.add("glow-warning");
    
    document.getElementById("line-cache-gpu").classList.add("line-active-warning");
    
    const inferenceNode = document.getElementById("node-inference-engine");
    inferenceNode.querySelector(".active-overlay").style.opacity = 1;
    inferenceNode.classList.add("glow-warning");
    textGpuStatus.innerText = "GPU Suffix Only (Cache Loaded)";
    
  } else {
    // Cache Miss path (Hashing Check ➔ Inference GPU ➔ Feedback write back to KV cache)
    document.getElementById("line-hash-gpu").classList.add("line-active-warning");
    
    const inferenceNode = document.getElementById("node-inference-engine");
    inferenceNode.querySelector(".active-overlay").style.opacity = 1;
    inferenceNode.classList.add("glow-warning");
    textGpuStatus.innerText = "GPU Full Prompt Computation";
    
    // Feedback path back to KV Cache
    setTimeout(() => {
      document.getElementById("line-gpu-cache-feedback").classList.add("line-active-warning");
      document.getElementById("node-kv-cache").querySelector(".active-overlay").style.opacity = 1;
      document.getElementById("node-kv-cache").classList.add("glow-warning");
    }, 400);
  }

  // Response line back to source Client
  const responseLine = client === "VS Code Copilot Extension" ? "line-response-client1" : "line-response-client2";
  document.getElementById(responseLine).classList.add("line-active-primary");
}

function resetSvgStyles() {
  // Clear all glows & active overlays
  document.querySelectorAll(".node").forEach(node => {
    node.classList.remove("glow-primary", "glow-success", "glow-warning", "glow-purple");
    const overlay = node.querySelector(".active-overlay");
    if (overlay) overlay.style.opacity = 0;
  });
  
  // Clear all paths
  document.querySelectorAll("svg path, svg polygon").forEach(path => {
    path.classList.remove(
      "line-active", "line-active-primary", "line-active-warning", "line-active-purple"
    );
  });
  
  // Reset texts
  textIntentStatus.innerText = "Q1 (Code) ➔ HEAVY  |  Q2 (Summary) ➔ LIGHT";
  textGpuStatus.innerText = "vLLM / RadixAttention";
  flowCacheBadge.innerText = "NO REQUEST";
  flowCacheBadge.className = "flow-badge cache-badge";
  flowModelBadge.innerText = "NO MODEL";
  flowModelBadge.className = "flow-badge model-badge";
}

// Fetch and Render memories
async function fetchMemories(agentId) {
  try {
    let url = "/api/memories";
    if (agentId && agentId !== "all") {
      url += `?agent_id=${agentId}`;
    }
    const response = await fetch(url);
    const memories = await response.json();
    
    renderMemories(memories);
  } catch (err) {
    console.error("Error fetching memories:", err);
  }
}

// Render memories into container
function renderMemories(memories) {
  if (!memoryListContainer) return;
  
  if (!memories || !memories.length) {
    memoryListContainer.innerHTML = `
      <div class="text-center text-muted py-4" style="font-size: 0.85rem;">
        No long-term agent memories stored.
      </div>
    `;
    return;
  }
  
  memoryListContainer.innerHTML = "";
  memories.forEach(memory => {
    // Determine friendly agent display name & badge class
    let agentName = memory.agent_id;
    let badgeClass = `agent-badge-${memory.agent_id}`;
    if (memory.agent_id === "vscode_agent") {
      agentName = "VSCode AI";
    } else if (memory.agent_id === "antigravity") {
      agentName = "Antigravity";
    } else if (memory.agent_id === "codex") {
      agentName = "Codex";
    }
    
    const div = document.createElement("div");
    div.className = "memory-item";
    div.innerHTML = `
      <span class="agent-badge-pill ${badgeClass}">${agentName}</span>
      <div class="memory-item-content">${escapeHtml(memory.fact)}</div>
      <button class="memory-item-delete-btn" data-id="${memory.id}" title="Delete fact">
        <i data-lucide="trash-2" style="width: 14px; height: 14px;"></i>
      </button>
    `;
    
    // Wire delete button listener
    div.querySelector(".memory-item-delete-btn").addEventListener("click", async (e) => {
      e.stopPropagation();
      if (confirm(`Delete memory fact: "${memory.fact}"?`)) {
        await deleteMemory(memory.id);
      }
    });
    
    memoryListContainer.appendChild(div);
  });
  
  // Re-run lucide to render trash icons
  lucide.createIcons();
}

// Helper to escape HTML to prevent XSS
function escapeHtml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

// Add memory fact manually
async function handleAddMemorySubmit(e) {
  e.preventDefault();
  const agentId = memoryAgentSelect.value;
  const fact = memoryFactInput.value.trim();
  
  if (!fact) return;
  
  try {
    const response = await fetch("/api/memories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ agent_id: agentId, fact: fact })
    });
    
    if (response.ok) {
      addMemoryModal.classList.remove("open");
      addMemoryForm.reset();
      
      // Refresh current filtered memories view
      const activeTab = document.querySelector(".memory-filter .filter-tab.active");
      const currentAgent = activeTab ? activeTab.getAttribute("data-agent") : "all";
      fetchMemories(currentAgent);
    } else {
      const errData = await response.json();
      alert(`Error: ${errData.detail || "Failed to add memory fact"}`);
    }
  } catch (err) {
    console.error("Error adding memory:", err);
  }
}

// Delete memory fact
async function deleteMemory(memoryId) {
  try {
    const response = await fetch(`/api/memories/${memoryId}`, {
      method: "DELETE"
    });
    
    if (response.ok) {
      const activeTab = document.querySelector(".memory-filter .filter-tab.active");
      const currentAgent = activeTab ? activeTab.getAttribute("data-agent") : "all";
      fetchMemories(currentAgent);
    } else {
      alert("Failed to delete memory fact");
    }
  } catch (err) {
    console.error("Error deleting memory:", err);
  }
}

// Clear all memories for active agent filter
async function handleClearMemories() {
  const activeTab = document.querySelector(".memory-filter .filter-tab.active");
  const agent = activeTab ? activeTab.getAttribute("data-agent") : "all";
  
  if (agent === "all") {
    alert("Please select a specific agent (Antigravity, Codex, or VSCode AI) to clear its memories.");
    return;
  }
  
  let agentDisplay = agent === "vscode_agent" ? "VSCode AI" : agent.charAt(0).toUpperCase() + agent.slice(1);
  if (!confirm(`Are you sure you want to clear all memory facts for the ${agentDisplay} agent?`)) {
    return;
  }
  
  try {
    const response = await fetch("/api/memories/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ agent_id: agent })
    });
    
    if (response.ok) {
      fetchMemories(agent);
    } else {
      alert("Failed to clear memories");
    }
  } catch (err) {
    console.error("Error clearing memories:", err);
  }
}

