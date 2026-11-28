"""Mémoire structurée (SQLite) : faits, préférences, tâches et graphe de preuves."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from config.settings import settings
from src.observability.events import emit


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
        # Plusieurs agents (et plusieurs connexions) écrivent dans la même base :
        # WAL + timeout évitent les "database is locked" sur les claims concurrents.
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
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
        # P3 : tableau noir partagé, calqué sur le harness Fable 5.2.
        self._execute("""CREATE TABLE IF NOT EXISTS announce (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, author TEXT, text TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self._execute("""CREATE TABLE IF NOT EXISTS assign (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, helper TEXT, task_ref TEXT, role TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self._execute("""CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, agent TEXT, text TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self._execute("""CREATE TABLE IF NOT EXISTS subtasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, parent_id INTEGER DEFAULT 0, source_task_id INTEGER,
            depth INTEGER DEFAULT 0, title TEXT, detail TEXT, agent TEXT,
            artifacts TEXT DEFAULT '[]', status TEXT DEFAULT 'open',
            claimed_by TEXT DEFAULT '', attempts INTEGER DEFAULT 0,
            summary TEXT DEFAULT '', artifact TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at TIMESTAMP
        )""")
        self._execute("""CREATE TABLE IF NOT EXISTS landed (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, task_ref TEXT, agent TEXT, summary TEXT, artifact TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        # P5 : une sous-tâche revendiquée mais pas rendue peut être reprise par
        # un autre helper. Migration douce pour les bases créées en P3/P4.
        cols = {row[1] for row in self._fetchall("PRAGMA table_info(subtasks)", ())}
        if "claimed_at" not in cols:
            try:
                self._execute("ALTER TABLE subtasks ADD COLUMN claimed_at TIMESTAMP")
                self._execute(
                    """UPDATE subtasks SET claimed_at=created_at
                       WHERE claimed_by IS NOT NULL AND claimed_by<>'' AND claimed_at IS NULL"""
                )
            except sqlite3.OperationalError:
                pass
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

    def query_shared(self, sql: str, params: tuple = ()) -> str:
        """SELECT borné sur la base partagée (timeout 5 s, 200 lignes, 256 KiB)."""
        limit_s = float(getattr(settings, "board_sql_timeout", 5.0))
        started = time.time()

        def _progress() -> int:
            return 1 if time.time() - started > limit_s else 0

        with self._lock:
            self.conn.set_progress_handler(_progress, 1000)
            try:
                cur = self.conn.execute(sql, tuple(params))
                rows = cur.fetchmany(int(getattr(settings, "board_max_rows", 200)))
                keys = [d[0] for d in (cur.description or [])]
            finally:
                self.conn.set_progress_handler(None, 0)
        text = json.dumps([dict(zip(keys, row, strict=False)) for row in rows], ensure_ascii=False, default=str)
        cap = int(getattr(settings, "board_max_bytes", 262_144))
        return text if len(text) <= cap else text[:cap] + "\n[TRONQUÉ]"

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
        return [dict(zip(keys, row, strict=False)) for row in self._fetchall(sql, tuple(args))]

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

    # ---- Tableau noir partagé (P3) ----
    # Un agent peut annoncer, assigner, noter, revendiquer une tâche, la
    # découper en sous-tâches et déposer son résultat. C'est le mécanisme qui
    # remplace l'ancien lead qui distribuait lui-même les tâches.

    BOARD_TABLES = ("announce", "assign", "notes", "subtasks", "landed")

    def post_announcement(self, thread_id: str, author: str, text: str) -> int:
        cur = self._execute(
            "INSERT INTO announce (thread_id, author, text) VALUES (?,?,?)",
            (thread_id, author, str(text)[:4000]),
        )
        self._commit()
        return int(cur.lastrowid)

    def announcements(self, thread_id: str, n: int = 5) -> list[dict]:
        rows = self._fetchall(
            "SELECT id, author, text FROM announce WHERE thread_id=? ORDER BY id DESC LIMIT ?",
            (thread_id, int(n)),
        )
        return [{"id": r[0], "author": r[1], "text": r[2]} for r in rows][::-1]

    def post_note(self, thread_id: str, agent: str, text: str) -> int:
        cur = self._execute(
            "INSERT INTO notes (thread_id, agent, text) VALUES (?,?,?)",
            (thread_id, agent, str(text)[:4000]),
        )
        self._commit()
        return int(cur.lastrowid)

    def notes(self, thread_id: str, n: int = 5) -> list[dict]:
        rows = self._fetchall(
            "SELECT id, agent, text FROM notes WHERE thread_id=? ORDER BY id DESC LIMIT ?",
            (thread_id, int(n)),
        )
        return [{"id": r[0], "agent": r[1], "text": r[2]} for r in rows][::-1]

    def assign_helper(self, thread_id: str, helper: str, task_ref: str, role: str = "helper") -> int:
        cur = self._execute(
            "INSERT INTO assign (thread_id, helper, task_ref, role) VALUES (?,?,?,?)",
            (thread_id, helper, str(task_ref)[:300], role),
        )
        self._commit()
        return int(cur.lastrowid)

    def add_subtask(
        self,
        thread_id: str,
        title: str,
        detail: str = "",
        parent_id: int = 0,
        source_task_id: int | None = None,
        agent: str = "",
        artifacts: list | None = None,
    ) -> int | None:
        parent_id = int(parent_id or 0)
        depth = 0
        if parent_id:
            row = self._fetchone(
                "SELECT depth, thread_id FROM subtasks WHERE id=?", (parent_id,)
            )
            if row is None or row[1] != thread_id:
                return None
            depth = int(row[0]) + 1
            if depth > int(getattr(settings, "board_max_depth", 8)):
                return None
        cur = self._execute(
            """INSERT INTO subtasks
               (thread_id, parent_id, source_task_id, depth, title, detail, agent, artifacts)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                thread_id, parent_id,
                int(source_task_id) if source_task_id is not None else None,
                depth, str(title)[:1000], str(detail or title)[:8000],
                str(agent or "")[:100],
                json.dumps(list(artifacts or []), ensure_ascii=False),
            ),
        )
        sid = int(cur.lastrowid)
        self._commit()
        return sid

    def sync_plan_subtasks(self, thread_id: str, plan: list[dict]) -> int:
        """Crée les sous-tâches manquantes pour les tâches du plan validé."""
        created = 0
        for task in plan or []:
            tid = task.get("id")
            if tid is None:
                continue
            exists = self._fetchone(
                "SELECT id FROM subtasks WHERE thread_id=? AND source_task_id=?",
                (thread_id, int(tid)),
            )
            if exists:
                continue
            self.add_subtask(
                thread_id,
                title=str(task.get("task", ""))[:1000],
                detail=str(task.get("task", "")),
                source_task_id=int(tid),
                agent=str(task.get("agent", "")),
                artifacts=list(task.get("expected_artifacts") or []),
            )
            created += 1
        return created

    def seed_board(self, thread_id: str, plan: list[dict]) -> int:
        """Le lead publie ses ordres une seule fois, comme dans le harness Fable."""
        if self.announcements(thread_id):
            return 0
        self.post_announcement(
            thread_id, "lead",
            "Tableau noir ouvert : lis les notes, revendique une sous-tâche, "
            "découpe-la si elle est trop grosse, puis dépose ton résultat.",
        )
        created = self.sync_plan_subtasks(thread_id, plan)
        emit("board_seeded", thread_id=thread_id, tasks=created)
        return created

    def open_subtasks(self, thread_id: str, n: int = 10) -> list[dict]:
        rows = self._fetchall(
            """SELECT id, parent_id, source_task_id, depth, title, detail, agent, artifacts
               FROM subtasks
               WHERE thread_id=? AND status='open' AND (claimed_by='' OR claimed_by IS NULL)
               ORDER BY depth DESC, id ASC LIMIT ?""",
            (thread_id, int(n)),
        )
        keys = ("id", "parent_id", "source_task_id", "depth", "title", "detail", "agent", "artifacts")
        out = []
        for row in rows:
            item = dict(zip(keys, row, strict=False))
            try:
                item["expected_artifacts"] = json.loads(item.pop("artifacts") or "[]")
            except (TypeError, ValueError):
                item["expected_artifacts"] = []
            out.append(item)
        return out

    def claim_subtask(self, sid: int, worker: str) -> bool:
        """Revendication atomique : un seul helper gagne, même en parallèle."""
        with self._lock:
            cur = self.conn.execute(
                """UPDATE subtasks SET claimed_by=?, claimed_at=CURRENT_TIMESTAMP,
                          attempts=attempts+1
                   WHERE id=? AND status='open' AND (claimed_by='' OR claimed_by IS NULL)""",
                (str(worker)[:100], int(sid)),
            )
            ok = int(cur.rowcount) == 1
            if ok:
                self.conn.commit()
        return ok

    def reap_idle_subtasks(self, thread_id: str, timeout_s: int | None = None) -> int:
        """Libère les revendications trop anciennes ("il n'y a pas à attendre").

        Le helper peut avoir été tué, bloqué ou simplement oublié de rendre sa
        sous-tâche : elle redevient visible pour les autres helpers du thread.
        """
        timeout = max(1, int(timeout_s if timeout_s is not None
                             else getattr(settings, "helper_idle_timeout", 900)))
        with self._lock:
            cur = self.conn.execute(
                """UPDATE subtasks SET claimed_by=''
                   WHERE thread_id=? AND status='open'
                     AND claimed_by IS NOT NULL AND claimed_by<>''
                     AND claimed_at < datetime('now', ?)""",
                (str(thread_id), f"-{timeout} seconds"),
            )
            released = int(cur.rowcount)
            if released:
                self.conn.commit()
        return released

    def complete_subtask(
        self, sid: int, worker: str, summary: str = "", artifact: str = "", ok: bool = True
    ) -> str:
        """Dépose une réussite ou remet une tâche en attente pour un autre helper."""
        with self._lock:
            row = self.conn.execute(
                "SELECT attempts, thread_id, title, source_task_id FROM subtasks WHERE id=?",
                (int(sid),),
            ).fetchone()
            if row is None:
                return "missing"
            attempts = int(row[0] or 0)
            if ok:
                self.conn.execute(
                    "UPDATE subtasks SET status='done', summary=?, artifact=?, completed_at=CURRENT_TIMESTAMP "
                    "WHERE id=?",
                    (str(summary)[:2000], str(artifact)[:1000], int(sid)),
                )
                self.conn.execute(
                    "INSERT INTO landed (thread_id, task_ref, agent, summary, artifact) VALUES (?,?,?,?,?)",
                    (row[1], f"sub-{sid}", worker, str(summary)[:2000], str(artifact)[:1000]),
                )
                status = "done"
            elif attempts >= max(1, int(getattr(settings, "board_max_attempts", 3))):
                self.conn.execute(
                    "UPDATE subtasks SET status='failed', claimed_by='' WHERE id=?", (int(sid),)
                )
                status = "failed"
            else:
                self.conn.execute(
                    "UPDATE subtasks SET status='open', claimed_by='' WHERE id=?", (int(sid),)
                )
                status = "open"
            self.conn.commit()
        return status

    def fail_subtask(self, sid: int, reason: str = "") -> None:
        """Un helper bloqué par le monitor est retiré : sa tâche n'est pas retentée."""
        with self._lock:
            self.conn.execute(
                "UPDATE subtasks SET status='failed', claimed_by='', summary=? WHERE id=?",
                (str(reason)[:2000], int(sid)),
            )
            self.conn.commit()

    def board_context(self, thread_id: str, n: int = 6) -> str:
        """Résumé injecté dans le contexte des agents, comme un tour de table."""
        if not thread_id:
            return ""
        parts: list[str] = []
        ann = self.announcements(thread_id, n=2)
        if ann:
            parts.append("ORDRES DU LEAD :\n" + "\n".join(
                f"- [{a['author']}] {a['text'][:300]}" for a in ann
            ))
        open_tasks = self.open_subtasks(thread_id, n=n)
        if open_tasks:
            parts.append("SOUS-TÂCHES À REVENDIQUER :\n" + "\n".join(
                f"- #{t['id']} (profondeur {t['depth']}, agent {t['agent'] or 'libre'}) "
                f"{t['title'][:180]}" for t in open_tasks
            ))
        recent_notes = self.notes(thread_id, n=n)
        if recent_notes:
            parts.append("NOTES DES AGENTS :\n" + "\n".join(
                f"- [{note['agent']}] {note['text'][:250]}" for note in recent_notes
            ))
        landed = self._fetchall(
            "SELECT task_ref, summary FROM landed WHERE thread_id=? ORDER BY id DESC LIMIT ?",
            (thread_id, int(n)),
        )
        if landed:
            parts.append("TRAVAUX DÉPOSÉS :\n" + "\n".join(
                f"- {r[0]}: {str(r[1])[:180]}" for r in landed
            ))
        if not parts:
            return ""
        return "TABLEAU NOIR PARTAGÉ (SQL) :\n" + "\n".join(parts)
