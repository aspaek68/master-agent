"""Mémoire hiérarchique locale (P6) : working / settled / archived.

Fable 5.2 tient un contexte ~1M et du « preserved thinking ». Ici on ne promet
pas un million de tokens : on compresse déterministiquement le journal JSONL en
snapshots bornés, puis on reconstruit un contexte court et pertinent par
similarité lexicale. Aucun LLM, aucun réseau, aucun coût : la mémoire reste
100 % locale et auditable.

Niveaux
- **working** : les derniers événements du thread (`MEMORY_WORKING_EVENTS`) ;
- **settled** : faits structurés, preuves et tableau noir (déjà en SQLite) ;
- **archived** : snapshots de décisions / erreurs / validations, compactés une
  seule fois, qui survivent aux sessions et aux reprises.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter

from config.settings import settings
from src.observability.events import emit, events_path

_TOKEN = re.compile(r"[A-Za-zÀ-ÿ0-9_]{3,}")
_HIGHLIGHT_EVENTS = {
    "plan", "fallback", "validate", "review", "run_end", "budget",
    "monitor_block", "team_stop", "subtask_exhausted", "idle_reassigned",
    "time_reminder", "long_run_end", "checkpoint_resumed", "node_error",
}


def tokens(text: str) -> set[str]:
    """Tokens minuscules pour un score lexical déterministe."""
    return {t.lower() for t in _TOKEN.findall(str(text or ""))}


class HierarchicalMemory:
    """Gestionnaire de mémoire hiérarchique sur la base SQLite existante."""

    def __init__(self, db_path: str | None = None):
        from src.memory.structured import StructuredMemory

        self.db = StructuredMemory(db_path=db_path)
        self.db._execute("""CREATE TABLE IF NOT EXISTS memory_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT, from_ts REAL, to_ts REAL,
            counts TEXT, highlights TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""")
        self.db._execute(
            "CREATE INDEX IF NOT EXISTS idx_snapshots_thread ON memory_snapshots(thread_id, to_ts)"
        )
        self.db._commit()

    # ---- Journal ----

    def load_events(self, thread_id: str | None = None) -> list[dict]:
        """Lit le journal (borne fixe) ; optionnellement filtré par thread."""
        cap = max(1, int(getattr(settings, "memory_journal_cap", 20_000)))
        try:
            path = events_path()
            if not path.exists():
                return []
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-cap:]
            out: list[dict] = []
            for line in lines:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                # Les événements internes de compaction ne doivent pas
                # eux-mêmes être compactés : sinon chaque passe déplace la
                # fenêtre et crée un snapshot fantôme.
                if rec.get("event") == "memory_compacted":
                    continue
                if thread_id is None or rec.get("thread_id") == thread_id:
                    out.append(rec)
            return out
        except Exception:
            return []

    # ---- Compression ----

    @staticmethod
    def _highlights(chunk: list[dict], limit: int = 8) -> list[str]:
        """Faits marquants d'un lot, triés du plus ancien au plus récent."""
        picked: list[tuple[float, str]] = []
        for event in chunk:
            name = str(event.get("event", ""))
            if name not in _HIGHLIGHT_EVENTS:
                continue
            detail = " ".join(
                f"{k}={str(v)[:90]}" for k, v in event.items()
                if k not in ("ts", "event", "thread_id") and v not in (None, "", [], {})
            )[:180]
            picked.append((float(event.get("ts", 0)), f"{name}: {detail}".strip()))
        picked.sort(key=lambda item: item[0])
        return [text for _, text in picked[-max(1, limit):]]

    def compact(self, thread_id: str, now: float | None = None) -> int:
        """Archive les événements sortis de la fenêtre active. Idempotent.

        Le `to_ts` du dernier snapshot sert de curseur : un checkpoint rejoué ou
        une relecture du journal ne crée pas de doublon.
        """
        if not getattr(settings, "hierarchical_memory", True) or not thread_id:
            return 0
        now = float(time.time() if now is None else now)
        events = self.load_events(thread_id)
        working = max(1, int(getattr(settings, "memory_working_events", 40)))
        old = events[:-working] if len(events) > working else []
        if not old:
            return 0
        row = self.db._fetchone(
            "SELECT MAX(to_ts) FROM memory_snapshots WHERE thread_id=?", (thread_id,)
        )
        cursor = float(row[0]) if row and row[0] is not None else 0.0
        pending = [e for e in old if float(e.get("ts", 0)) > cursor + 1e-6]
        if not pending:
            return 0

        size = max(1, int(getattr(settings, "memory_snapshot_events", 150)))
        created = 0
        for start in range(0, len(pending), size):
            chunk = pending[start:start + size]
            counts = dict(Counter(str(e.get("event", "?")) for e in chunk))
            highlights = self._highlights(chunk)
            self.db._execute(
                """INSERT INTO memory_snapshots
                   (thread_id, from_ts, to_ts, counts, highlights)
                   VALUES (?,?,?,?,?)""",
                (
                    str(thread_id)[:200],
                    float(chunk[0].get("ts", 0)),
                    float(chunk[-1].get("ts", now)),
                    json.dumps(counts, ensure_ascii=False),
                    json.dumps(highlights, ensure_ascii=False),
                ),
            )
            created += 1
        self.db._commit()
        if created:
            emit("memory_compacted", thread_id=thread_id,
                 snapshots=created, events=len(pending), cursor=round(cursor, 3))
        return created

    # ---- Reconstruction ----

    def snapshots(self, thread_id: str, n: int = 4) -> list[dict]:
        rows = self.db._fetchall(
            """SELECT from_ts, to_ts, counts, highlights FROM memory_snapshots
               WHERE thread_id=? ORDER BY id DESC LIMIT ?""",
            (thread_id, max(1, int(n))),
        )
        out = []
        for from_ts, to_ts, counts, highlights in rows:
            try:
                counts_d = json.loads(counts or "{}")
                highlights_l = json.loads(highlights or "[]")
            except (TypeError, ValueError):
                counts_d, highlights_l = {}, []
            out.append({"from_ts": from_ts, "to_ts": to_ts,
                        "counts": counts_d, "highlights": highlights_l})
        return out

    def stats(self, thread_id: str) -> dict:
        events = self.load_events(thread_id)
        working = max(1, int(getattr(settings, "memory_working_events", 40)))
        row = self.db._fetchone(
            "SELECT COUNT(1), COALESCE(MAX(to_ts),0) FROM memory_snapshots WHERE thread_id=?",
            (thread_id,),
        )
        return {
            "thread_id": thread_id,
            "journal_events": len(events),
            "working_events": min(working, len(events)),
            "snapshots": int(row[0]) if row else 0,
            "archived_until": float(row[1]) if row else 0.0,
        }

    def context(self, thread_id: str, query: str = "", budget: int | None = None) -> str:
        """Contexte borné : archives, faits pertinents, puis événements chauds."""
        if not getattr(settings, "hierarchical_memory", True):
            return ""
        if getattr(settings, "memory_compact_on_load", True):
            try:
                self.compact(thread_id)
            except Exception:
                pass
        limit = max(512, int(budget if budget is not None
                             else getattr(settings, "memory_context_chars", 6000)))
        qtok = tokens(query)
        blocks: list[str] = []

        archived = self.snapshots(thread_id)
        if archived:
            lines: list[str] = []
            for snap in archived[:3]:
                top = sorted(snap["counts"].items(), key=lambda kv: kv[1], reverse=True)[:6]
                counts = ", ".join(f"{k}:{v}" for k, v in top)
                lines.append(
                    f"- {int(snap['from_ts'])}→{int(snap['to_ts'])} [{counts}]"
                )
                lines += [f"  • {h[:160]}" for h in snap["highlights"][:4]]
            blocks.append("MÉMOIRE ARCHIVÉE (snapshots) :\n" + "\n".join(lines))

        if qtok:
            facts = self.db.search_facts()
            ranked = sorted(
                facts,
                key=lambda f: len(qtok & tokens(f"{f.get('key','')} {f.get('value','')}")),
                reverse=True,
            )
            relevant = [
                f"- {f['key']}: {str(f['value'])[:160]}"
                for f in ranked[:8]
                if qtok & tokens(f"{f.get('key','')} {f.get('value','')}")
            ]
            if relevant:
                blocks.append("FAITS PERTINENTS :\n" + "\n".join(relevant))

        working = max(1, int(getattr(settings, "memory_working_events", 40)))
        events = self.load_events(thread_id)[-working:]
        if events:
            lines = [
                f"- {e.get('event', '?')}: " + " ".join(
                    f"{k}={str(v)[:70]}" for k, v in e.items()
                    if k not in ("ts", "event", "thread_id") and v not in (None, "", [], {})
                )[:150]
                for e in events
            ]
            blocks.append("ÉVÉNEMENTS RÉCENTS :\n" + "\n".join(lines))

        if not blocks:
            return ""
        kept: list[str] = []
        used = 0
        for block in blocks:
            if used + len(block) > limit and kept:
                break
            if used + len(block) > limit:
                block = block[:limit]
            kept.append(block)
            used += len(block) + 1
            if used >= limit:
                break
        prefix = "MÉMOIRE HIÉRARCHIQUE (P6) :\n"
        return (prefix + "\n\n".join(kept))[:limit]
