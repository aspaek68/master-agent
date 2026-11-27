"""Mémoire structurée (SQLite) : faits, préférences, historique des tâches."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from config.settings import settings


class StructuredMemory:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or settings.sqlite_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS facts (
                key TEXT PRIMARY KEY, value TEXT, tags TEXT, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT, query TEXT, plan TEXT, result TEXT, status TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT, role TEXT, content TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        self.conn.commit()

    def set_fact(self, key: str, value: Any, tags: str = ""):
        self.conn.execute(
            "INSERT OR REPLACE INTO facts (key, value, tags) VALUES (?,?,?)",
            (key, json.dumps(value, ensure_ascii=False), tags),
        )
        self.conn.commit()

    def get_fact(self, key: str) -> Any:
        cur = self.conn.execute("SELECT value FROM facts WHERE key=?", (key,))
        row = cur.fetchone()
        return json.loads(row[0]) if row else None

    def search_facts(self, tag: str = "") -> list[dict]:
        if tag:
            cur = self.conn.execute("SELECT key, value, tags FROM facts WHERE tags LIKE ?", (f"%{tag}%",))
        else:
            cur = self.conn.execute("SELECT key, value, tags FROM facts")
        return [{"key": r[0], "value": json.loads(r[1]), "tags": r[2]} for r in cur.fetchall()]

    def log_task(self, query: str, plan: list, result: str, status: str = "done"):
        self.conn.execute(
            "INSERT INTO tasks (query, plan, result, status) VALUES (?,?,?,?)",
            (query, json.dumps(plan, ensure_ascii=False), result, status),
        )
        self.conn.commit()

    def recent_tasks(self, n: int = 10) -> list[dict]:
        cur = self.conn.execute("SELECT id, query, status, created_at FROM tasks ORDER BY id DESC LIMIT ?", (n,))
        return [{"id": r[0], "query": r[1], "status": r[2], "created_at": r[3]} for r in cur.fetchall()]

    def add_message(self, thread_id: str, role: str, content: str):
        self.conn.execute("INSERT INTO messages (thread_id, role, content) VALUES (?,?,?)", (thread_id, role, content))
        self.conn.commit()

    def get_conversation(self, thread_id: str, n: int = 20) -> list[dict]:
        cur = self.conn.execute(
            "SELECT role, content FROM messages WHERE thread_id=? ORDER BY id DESC LIMIT ?", (thread_id, n)
        )
        rows = cur.fetchall()[::-1]
        return [{"role": r[0], "content": r[1]} for r in rows]

    def clear_thread(self, thread_id: str):
        self.conn.execute("DELETE FROM messages WHERE thread_id=?", (thread_id,))
        self.conn.commit()