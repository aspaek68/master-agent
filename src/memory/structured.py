"""Mémoire structurée (SQLite) : faits, préférences, tâches et graphe de preuves."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from config.settings import settings


class StructuredMemory:
    """Stockage local partagé.

    La connexion est protégée par un verrou : les helpers du lead peuvent
    écrire des preuves simultanément dans des threads différents.
    """

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or settings.sqlite_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._execute("""CREATE TABLE IF NOT EXISTS facts (
            key TEXT PRIMARY KEY, value TEXT, tags TEXT, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self._execute("""CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, query TEXT, plan TEXT, result TEXT,
            status TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self._execute("""CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT, role TEXT, content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        # P1 : graphe de preuves partagé entre agents.
        self._execute("""CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, task_id INTEGER, agent TEXT, claim TEXT,
            evidence_path TEXT, verified_by TEXT, status TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self._commit()

    # ---- Accès SQLite sérialisé ----

    def _execute(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, args)

    def _fetchall(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def _fetchone(self, sql: str, args: tuple = ()) -> tuple | None:
        with self._lock:
            return self.conn.execute(sql, args).fetchone()

    def _commit(self) -> None:
        with self._lock:
            self.conn.commit()

    # ---- Faits ----

    def set_fact(self, key: str, value: Any, tags: str = ""):
        self._execute(
            "INSERT OR REPLACE INTO facts (key, value, tags) VALUES (?,?,?)",
            (key, json.dumps(value, ensure_ascii=False), tags),
        )
        self._commit()

    def get_fact(self, key: str) -> Any:
        row = self._fetchone("SELECT value FROM facts WHERE key=?", (key,))
        return json.loads(row[0]) if row else None

    def search_facts(self, tag: str = "") -> list[dict]:
        if tag:
            rows = self._fetchall("SELECT key, value, tags FROM facts WHERE tags LIKE ?", (f"%{tag}%",))
        else:
            rows = self._fetchall("SELECT key, value, tags FROM facts")
        return [{"key": r[0], "value": json.loads(r[1]), "tags": r[2]} for r in rows]

    # ---- Tâches ----

    def log_task(self, query: str, plan: list, result: str, status: str = "done"):
        self._execute(
            "INSERT INTO tasks (query, plan, result, status) VALUES (?,?,?,?)",
            (query, json.dumps(plan, ensure_ascii=False), result, status),
        )
        self._commit()

    def recent_tasks(self, n: int = 10) -> list[dict]:
        rows = self._fetchall(
            "SELECT id, query, status, created_at FROM tasks ORDER BY id DESC LIMIT ?", (n,)
        )
        return [{"id": r[0], "query": r[1], "status": r[2], "created_at": r[3]} for r in rows]

    # ---- Conversation ----

    def add_message(self, thread_id: str, role: str, content: str):
        self._execute(
            "INSERT INTO messages (thread_id, role, content) VALUES (?,?,?)",
            (thread_id, role, content),
        )
        self._commit()

    def get_conversation(self, thread_id: str, n: int = 20) -> list[dict]:
        rows = self._fetchall(
            "SELECT role, content FROM messages WHERE thread_id=? ORDER BY id DESC LIMIT ?",
            (thread_id, n),
        )[::-1]
        return [{"role": r[0], "content": r[1]} for r in rows]

    def clear_thread(self, thread_id: str):
        self._execute("DELETE FROM messages WHERE thread_id=?", (thread_id,))
        self._commit()

    # ---- Graphe de preuves (P1) ----

    def add_claim(
        self,
        thread_id: str,
        task_id: int,
        agent: str,
        claim: str,
        evidence_path: str = "",
        verified_by: str = "",
        status: str = "unverified",
    ) -> int:
        cur = self._execute(
            """INSERT INTO claims (thread_id, task_id, agent, claim, evidence_path, verified_by, status)
               VALUES (?,?,?,?,?,?,?)""",
            (thread_id, int(task_id), agent, str(claim)[:2000], str(evidence_path), verified_by, status),
        )
        claim_id = int(cur.lastrowid)
        self._commit()
        return claim_id

    def verify_claim(self, claim_id: int, verified_by: str, status: str = "verified") -> None:
        self._execute(
            "UPDATE claims SET verified_by=?, status=? WHERE id=?",
            (verified_by, status, int(claim_id)),
        )
        self._commit()

    def verify_claims(
        self,
        thread_id: str,
        verified_by: str,
        status: str = "verified",
        only_with_evidence: bool = True,
    ) -> int:
        """Valide les preuves d'un thread après la vérification visuelle."""
        sql = "UPDATE claims SET verified_by=?, status=? WHERE thread_id=?"
        args: list[Any] = [verified_by, status, thread_id]
        if only_with_evidence:
            sql += " AND evidence_path<>''"
        cur = self._execute(sql, tuple(args))
        self._commit()
        return int(cur.rowcount)

    def get_claims(self, thread_id: str = "", status: str = "", n: int = 50) -> list[dict]:
        sql = "SELECT id, thread_id, task_id, agent, claim, evidence_path, verified_by, status FROM claims"
        wheres, args = [], []
        if thread_id:
            wheres.append("thread_id=?")
            args.append(thread_id)
        if status:
            wheres.append("status=?")
            args.append(status)
        if wheres:
            sql += " WHERE " + " AND ".join(wheres)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(n))
        keys = ("id", "thread_id", "task_id", "agent", "claim", "evidence_path", "verified_by", "status")
        return [dict(zip(keys, row)) for row in self._fetchall(sql, tuple(args))]

    def claims_context(self, thread_id: str = "", n: int = 5) -> str:
        """Résumé lisible des preuves vérifiées, injecté dans le contexte des agents."""
        claims = self.get_claims(thread_id, status="verified", n=n)
        if not claims:
            return ""
        lines = []
        for c in reversed(claims):
            lines.append(
                f"- [{c['agent']}] {c['claim'][:300]} "
                f"(preuve: {c['evidence_path'] or 'n/a'}, validé par {c['verified_by']})"
            )
        return "PREUVES VÉRIFIÉES (graphe de preuves) :\n" + "\n".join(lines)
