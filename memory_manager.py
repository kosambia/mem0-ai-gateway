import os
import json
import sqlite3
import re
import asyncio
from typing import List, Dict, Any, Optional
from openai import OpenAI

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gateway.db")

class MemoryManager:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self.init_db()
        
        # Initialize OpenAI client if API key is present
        self.api_key = os.environ.get("OPENAI_API_KEY")
        self.openai_client = None
        if self.api_key:
            try:
                self.openai_client = OpenAI(api_key=self.api_key)
            except Exception as e:
                print(f"Error initializing OpenAI client in MemoryManager: {e}")

    def init_db(self):
        """Initializes memories and memory logs tables."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # SQLite table to store persistent agent memory facts
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            user_id TEXT DEFAULT 'default',
            session_id TEXT DEFAULT 'default',
            fact TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)
        
        # SQLite table to log memory modification actions (ADD, UPDATE, DELETE) for telemetry/dashboard
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS memory_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            agent_id TEXT NOT NULL,
            action TEXT NOT NULL,   -- 'ADD', 'UPDATE', 'DELETE'
            fact TEXT NOT NULL,
            old_fact TEXT DEFAULT NULL
        )
        """)
        
        conn.commit()
        conn.close()

    def get_memories(self, agent_id: str, user_id: str = "default", session_id: str = "default") -> List[Dict[str, Any]]:
        """Retrieves memories for a specific agent (and optionally user/session)."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # Retrieve agent specific memories, or fall back to general ones if needed
            cursor.execute(
                "SELECT * FROM agent_memories WHERE agent_id = ? AND user_id = ? ORDER BY created_at DESC", 
                (agent_id, user_id)
            )
            rows = cursor.fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            print(f"Error fetching memories from DB: {e}")
            return []

    def get_all_memories(self) -> List[Dict[str, Any]]:
        """Retrieves all memories across all agents."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM agent_memories ORDER BY agent_id ASC, updated_at DESC")
            rows = cursor.fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            print(f"Error fetching all memories: {e}")
            return []

    def get_memory_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieves recent memory alteration logs for dashboard."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM memory_logs ORDER BY timestamp DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()
            conn.close()
            return [dict(r) for r in rows]
        except Exception as e:
            print(f"Error fetching memory logs: {e}")
            return []

    def add_memory(self, agent_id: str, fact: str, user_id: str = "default", session_id: str = "default") -> int:
        """Manually adds a memory fact and logs the action."""
        # Avoid duplicate exact facts
        existing = self.get_memories(agent_id, user_id, session_id)
        for m in existing:
            if m["fact"].strip().lower() == fact.strip().lower():
                return m["id"]

        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO agent_memories (agent_id, user_id, session_id, fact) VALUES (?, ?, ?, ?)",
                (agent_id, user_id, session_id, fact)
            )
            memory_id = cursor.lastrowid
            
            # Log action
            cursor.execute(
                "INSERT INTO memory_logs (agent_id, action, fact) VALUES (?, 'ADD', ?)",
                (agent_id, fact)
            )
            
            conn.commit()
            conn.close()
            return memory_id
        except Exception as e:
            print(f"Error adding memory: {e}")
            return -1

    def update_memory(self, memory_id: int, new_fact: str) -> bool:
        """Updates a memory fact and logs the action."""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Retrieve old fact for logging
            cursor.execute("SELECT agent_id, fact FROM agent_memories WHERE id = ?", (memory_id,))
            row = cursor.fetchone()
            if not row:
                conn.close()
                return False
            
            agent_id, old_fact = row
            
            cursor.execute(
                "UPDATE agent_memories SET fact = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (new_fact, memory_id)
            )
            
            # Log action
            cursor.execute(
                "INSERT INTO memory_logs (agent_id, action, fact, old_fact) VALUES (?, 'UPDATE', ?, ?)",
                (agent_id, new_fact, old_fact)
            )
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error updating memory: {e}")
            return False

    def delete_memory(self, memory_id: int) -> bool:
        """Deletes a memory fact and logs the action."""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Retrieve fact for logging
            cursor.execute("SELECT agent_id, fact FROM agent_memories WHERE id = ?", (memory_id,))
            row = cursor.fetchone()
            if not row:
                conn.close()
                return False
            
            agent_id, fact = row
            
            cursor.execute("DELETE FROM agent_memories WHERE id = ?", (memory_id,))
            
            # Log action
            cursor.execute(
                "INSERT INTO memory_logs (agent_id, action, fact) VALUES (?, 'DELETE', ?)",
                (agent_id, fact)
            )
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error deleting memory: {e}")
            return False

    def clear_memories(self, agent_id: str) -> bool:
        """Clears all memories for an agent."""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("SELECT fact FROM agent_memories WHERE agent_id = ?", (agent_id,))
            rows = cursor.fetchall()
            
            cursor.execute("DELETE FROM agent_memories WHERE agent_id = ?", (agent_id,))
            
            # Log clear action for each
            for row in rows:
                cursor.execute(
                    "INSERT INTO memory_logs (agent_id, action, fact) VALUES (?, 'DELETE', ?)",
                    (agent_id, row[0])
                )
                
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error clearing memories: {e}")
            return False

    def extract_and_update_memory(self, agent_id: str, messages: List[Dict[str, Any]], response_text: str, user_id: str = "default", session_id: str = "default"):
        """Asynchronously processes messages to extract facts and update SQLite."""
        
        # Prepare dialogue text
        dialogue = ""
        for m in messages[-3:]:  # Focus on the last few exchanges to capture fresh context
            role = m.get("role", "user")
            content = m.get("content", "")
            dialogue += f"{role.upper()}: {content}\n"
        dialogue += f"ASSISTANT: {response_text}\n"

        if self.openai_client:
            # Execute LLM Fact Extraction & Conflict Resolution (Real Mem0 Path)
            try:
                existing_memories = self.get_memories(agent_id, user_id, session_id)
                existing_facts_str = "\n".join([f"- {m['fact']} (ID: {m['id']})" for m in existing_memories])
                
                system_prompt = f"""You are a precise Memory Manager for an AI agent workspace.
Your task is to analyze the dialogue and manage the agent's long-term memory.

Existing memories for agent '{agent_id}':
{existing_facts_str if existing_facts_str else "(No memories stored yet)"}

Instructions:
1. Extract new concrete preferences, configuration parameters, project structures, and code styling rules from the dialogue (e.g. "User wants to use SQLite for local caching", "Project uses python venv at ../.venv").
2. Do not extract temporary review issues, generic debugging feedback, code snippets, greetings, or casual discussion.
3. Compare extracted facts with existing memories:
   - If a new fact contradicts/updates an existing memory, mark it as UPDATE with the corresponding memory ID.
   - If a new fact is already covered by an existing memory, do nothing (NOOP).
   - If a new fact is completely new, mark it as ADD.
   - If a memory is explicitly revoked or no longer valid (e.g. user says "never mind, don't use SQLite, use PostgreSQL"), mark it as DELETE.
4. Output MUST be valid JSON matching this schema:
{{
    "add": ["New fact 1", "New fact 2"],
    "update": [
        {{"id": 123, "new_fact": "Updated fact content"}}
    ],
    "delete": [124]
}}
Ensure you return only this JSON object."""

                response = self.openai_client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": f"Dialogue:\n{dialogue}"}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.1
                )
                
                output = json.loads(response.choices[0].message.content)
                
                # Perform DB updates
                conn = sqlite3.connect(self.db_path)
                cursor = conn.cursor()
                
                # Additions
                for fact in output.get("add", []):
                    # check duplicate
                    cursor.execute("SELECT id FROM agent_memories WHERE agent_id = ? AND LOWER(fact) = LOWER(?)", (agent_id, fact))
                    if not cursor.fetchone():
                        cursor.execute(
                            "INSERT INTO agent_memories (agent_id, user_id, session_id, fact) VALUES (?, ?, ?, ?)",
                            (agent_id, user_id, session_id, fact)
                        )
                        cursor.execute("INSERT INTO memory_logs (agent_id, action, fact) VALUES (?, 'ADD', ?)", (agent_id, fact))
                
                # Updates
                for item in output.get("update", []):
                    m_id = item.get("id")
                    new_fact = item.get("new_fact")
                    if m_id and new_fact:
                        cursor.execute("SELECT fact FROM agent_memories WHERE id = ?", (m_id,))
                        old_row = cursor.fetchone()
                        if old_row:
                            old_fact = old_row[0]
                            cursor.execute("UPDATE agent_memories SET fact = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_fact, m_id))
                            cursor.execute("INSERT INTO memory_logs (agent_id, action, fact, old_fact) VALUES (?, 'UPDATE', ?, ?)", (agent_id, new_fact, old_fact))
                
                # Deletions
                for m_id in output.get("delete", []):
                    cursor.execute("SELECT fact FROM agent_memories WHERE id = ?", (m_id,))
                    old_row = cursor.fetchone()
                    if old_row:
                        fact = old_row[0]
                        cursor.execute("DELETE FROM agent_memories WHERE id = ?", (m_id,))
                        cursor.execute("INSERT INTO memory_logs (agent_id, action, fact) VALUES (?, 'DELETE', ?)", (agent_id, fact))
                
                conn.commit()
                conn.close()
                print(f"[{agent_id.upper()} MEMORY] Successfully updated memory using OpenAI.")
                
            except Exception as e:
                print(f"Error executing OpenAI memory manager: {e}")
                self._run_fallback_heuristic_extractor(agent_id, dialogue, user_id, session_id)
        else:
            # Fallback Heuristics Simulator (offline/no key path)
            self._run_fallback_heuristic_extractor(agent_id, dialogue, user_id, session_id)

    def _run_fallback_heuristic_extractor(self, agent_id: str, dialogue: str, user_id: str, session_id: str):
        """Rule-based preference/fact extractor for offline mode."""
        print(f"[{agent_id.upper()} MEMORY] Running fallback heuristics fact extractor...")
        print(f"[{agent_id.upper()} MEMORY] Dialogue:\n{dialogue}")
        
        extracted_facts = []
        
        # 1. Parse for SQLite preferences
        if re.search(r"prefer\s+sqlite\s+over\s+postgres", dialogue, re.IGNORECASE) or \
           re.search(r"prefer\s+using\s+sqlite\s+over\s+postgres", dialogue, re.IGNORECASE):
            extracted_facts.append("User prefers SQLite over Postgres")
        elif re.search(r"prefer\s+postgres\s+over\s+sqlite", dialogue, re.IGNORECASE):
            extracted_facts.append("User prefers Postgres over SQLite")
            
        # 2. Parse for dotenv/config preferences
        if re.search(r"prefer\s+using\s+python-dotenv", dialogue, re.IGNORECASE) or \
           re.search(r"use\s+python-dotenv\s+for\s+handling\s+configuration", dialogue, re.IGNORECASE):
            extracted_facts.append("User prefers python-dotenv for handling configuration files")
        
        # 3. Parse for TypeScript & ESLint preferences
        if re.search(r"code\s+written\s+in\s+typescript\s+and\s+using\s+eslint", dialogue, re.IGNORECASE) or \
           re.search(r"typescript\s+and\s+eslint", dialogue, re.IGNORECASE) or \
           re.search(r"typescript\s+using\s+eslint", dialogue, re.IGNORECASE):
            extracted_facts.append("User wants all code written in TypeScript using ESLint")
            
        # 4. Parse general 'prefer/use' preferences or explicitly declared python preference
        if re.search(r"write\s+all\s+code\s+in\s+python", dialogue, re.IGNORECASE) or \
           re.search(r"prefer\s+using\s+python", dialogue, re.IGNORECASE) or \
           re.search(r"code\s+written\s+in\s+python", dialogue, re.IGNORECASE):
            extracted_facts.append("User prefers using Python")
            
        pref_matches = re.findall(r"(?:prefer\s+using|want\s+to\s+use|prefer)\s+([a-zA-Z0-9_\-\s\.]{3,20})(?:\.|\b|,|\n)", dialogue, re.IGNORECASE)
        for pm in pref_matches:
            cleaned = pm.strip()
            # Ignore common noise words
            if cleaned.lower() not in ["this", "that", "these", "code", "a", "the", "it", "to", "for"]:
                # Normalize capitalization
                if cleaned.lower() == "typescript":
                    fact = "User prefers using TypeScript"
                elif cleaned.lower() == "python":
                    fact = "User prefers using Python"
                elif cleaned.lower() == "react":
                    fact = "User prefers using React"
                elif cleaned.lower() == "sqlite":
                    fact = "User prefers using SQLite"
                else:
                    fact = f"User prefers using {cleaned}"
                
                if fact not in extracted_facts:
                    extracted_facts.append(fact)

        print(f"[{agent_id.upper()} MEMORY] Extracted Facts: {extracted_facts}")
        if not extracted_facts:
            return

        # Check for contradictions/conflicts and update memories
        existing_memories = self.get_memories(agent_id, user_id, session_id)
        
        for new_fact in extracted_facts:
            # Check for conflict resolution:
            # e.g., if existing contains "User prefers Postgres" and new is "User prefers SQLite"
            conflict_found = False
            for m in existing_memories:
                m_id = m["id"]
                m_text = m["fact"]
                
                # Check DB preferences contradiction
                if "sqlite" in new_fact.lower() and "postgres" in new_fact.lower():
                    if "sqlite" in m_text.lower() and "postgres" in m_text.lower() and new_fact != m_text:
                        # Contradiction: update old preference
                        self.update_memory(m_id, new_fact)
                        conflict_found = True
                        break
                
                # Check Code language contradiction (Python vs TypeScript)
                if ("python" in new_fact.lower() and "typescript" in m_text.lower()) or \
                   ("typescript" in new_fact.lower() and "python" in m_text.lower()):
                    self.update_memory(m_id, new_fact)
                    conflict_found = True
                    break
                
                # Check exact substring overlap e.g. "User prefers using TypeScript" vs "User wants all code written in TypeScript using ESLint"
                if ("typescript" in new_fact.lower() and "typescript" in m_text.lower()) or \
                   ("python-dotenv" in new_fact.lower() and "dotenv" in m_text.lower()):
                    # Update existing fact with the more specific one
                    if len(new_fact) > len(m_text):
                        self.update_memory(m_id, new_fact)
                    conflict_found = True
                    break
                    
                # If they are exactly the same
                if new_fact.strip().lower() == m_text.strip().lower():
                    conflict_found = True  # NOOP
                    break
            
            if not conflict_found:
                self.add_memory(agent_id, new_fact, user_id, session_id)
