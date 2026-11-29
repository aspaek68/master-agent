"""UI native (Tkinter, stdlib) — fonctionne sans navigateur ni serveur web.

Le graphe tourne dans un thread ; seules les lignes de log sont envoyées au
thread Tk via une file, pour garder l'interface réactive.
"""
from __future__ import annotations

import queue
import threading
import time
import uuid
from typing import Callable, Iterable

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError as exc:  # pragma: no cover - Python sans Tk
    tk = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]
    TK_ERROR = str(exc)
else:
    TK_ERROR = ""


def format_event(node: str, update: object) -> str:
    """Rendu compact d'un événement de stream pour la console native."""
    stamp = time.strftime("%H:%M:%S")
    if isinstance(update, dict):
        keys = [k for k in update if not k.startswith("_")]
        detail = ", ".join(str(k) for k in keys[:6])
        if "final_answer" in update:
            detail = "final_answer: " + str(update["final_answer"])[:120].replace("\n", " ")
        return f"[{stamp}] {node}: {detail}"
    return f"[{stamp}] {node}"


class NativeApp:
    """Fenêtre Tk minimale : requête, ZIP, budgets, log de streaming."""

    def __init__(self, root, on_run: Callable | None = None):
        if tk is None:
            raise RuntimeError(f"Tkinter indisponible: {TK_ERROR}")
        self.root = root
        self.on_run = on_run
        self.q: queue.Queue[str] = queue.Queue()
        self.running = False
        root.title("Master Agent — offline-first")
        root.geometry("920x640")

        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Demande").grid(row=0, column=0, sticky="w")
        self.query = tk.Text(top, height=4, wrap="word")
        self.query.grid(row=0, column=1, columnspan=3, sticky="ew")
        ttk.Label(top, text="ZIP (optionnel)").grid(row=1, column=0, sticky="w")
        self.zip_path = ttk.Entry(top)
        self.zip_path.grid(row=1, column=1, columnspan=3, sticky="ew")
        ttk.Label(top, text="Minutes").grid(row=2, column=0, sticky="w")
        self.minutes = ttk.Spinbox(top, from_=1, to=180, width=6)
        self.minutes.set("30")
        self.minutes.grid(row=2, column=1, sticky="w")
        ttk.Label(top, text="Révisions").grid(row=2, column=2, sticky="w")
        self.revisions = ttk.Spinbox(top, from_=0, to=5, width=6)
        self.revisions.set("2")
        self.revisions.grid(row=2, column=3, sticky="w")
        top.columnconfigure(1, weight=1)

        bar = ttk.Frame(root, padding=(8, 0))
        bar.pack(fill="x")
        self.run_btn = ttk.Button(bar, text="Lancer", command=self.start)
        self.run_btn.pack(side="left")
        ttk.Button(bar, text="Effacer", command=self.clear).pack(side="left", padx=6)
        self.status = ttk.Label(bar, text="Prêt — Ollama local, aucune clé requise")
        self.status.pack(side="left", padx=12)

        frame = ttk.Frame(root, padding=8)
        frame.pack(fill="both", expand=True)
        self.log = tk.Text(frame, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

    def clear(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def drain(self) -> None:
        while True:
            try:
                line = self.q.get_nowait()
            except queue.Empty:
                break
            self.append(line)
        if self.running:
            self.root.after(120, self.drain)

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self.run_btn.configure(state="disabled")
        self.status.configure(text="Exécution en cours…")
        self.clear()
        text = self.query.get("1.0", "end").strip()
        zip_path = self.zip_path.get().strip()
        minutes = self.minutes.get()
        revisions = self.revisions.get()
        thread_id = "native-" + uuid.uuid4().hex[:8]
        threading.Thread(
            target=self._worker,
            args=(text, zip_path, minutes, revisions, thread_id),
            daemon=True,
        ).start()
        self.root.after(120, self.drain)

    def _worker(self, text: str, zip_path: str, minutes, revisions, thread_id: str) -> None:
        try:
            events: Iterable[tuple[str, object]] = (
                self.on_run(text, thread_id=thread_id, zip_path=zip_path,
                            max_wall_time=float(minutes) * 60,
                            max_revisions=int(revisions))
                if self.on_run is not None else self._real_run(
                    text, thread_id, zip_path, float(minutes) * 60, int(revisions)
                )
            )
            for node, update in events:
                self.q.put(format_event(node, update))
        except Exception as exc:
            self.q.put(f"[erreur] {type(exc).__name__}: {str(exc)[:300]}")
        finally:
            self.q.put("[fin] run terminé")
            self.root.after(0, self._finished)

    @staticmethod
    def _real_run(text, thread_id, zip_path, max_wall_time, max_revisions):
        from src.orchestrator.graph import run_master_stream

        return run_master_stream(
            text, thread_id=thread_id, zip_path=zip_path,
            max_wall_time=max_wall_time, max_revisions=max_revisions,
        )

    def _finished(self) -> None:
        self.running = False
        self.run_btn.configure(state="normal")
        self.status.configure(text="Terminé")


def main() -> int:
    if tk is None:
        raise SystemExit(f"Tkinter requis pour l'UI native: {TK_ERROR}")
    root = tk.Tk()
    NativeApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
