"""Interface Streamlit du Master Agent (streaming, reprise, timeline P1)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st

from config.settings import settings
from src.observability.events import tail_events
from src.orchestrator.graph import graph_checkpoint_info, run_master, run_master_stream
from src.safety import monitor

st.set_page_config(page_title="Master Agent", page_icon="🧠", layout="wide")
st.title("🧠 Master Agent — inspiré de Claude Fable 5.2")

if "history" not in st.session_state:
    st.session_state.history = []
if "thread_id" not in st.session_state:
    st.session_state.thread_id = "default"
if "last_state" not in st.session_state:
    st.session_state.last_state = {}

with st.sidebar:
    st.header("Options")
    thread_id = st.text_input("Thread ID", value=st.session_state.thread_id)
    st.session_state.thread_id = thread_id
    stream_mode = st.checkbox("Streaming", value=True)
    resume = st.checkbox("Reprendre le checkpoint", value=False,
                         help="Reprend au dernier nœud du même Thread ID avec les preuves déjà produites.")
    uploaded = st.file_uploader("Image ou ZIP (optionnel)", type=["png", "jpg", "jpeg", "webp", "zip"])
    st.caption("ZIP collé (P7)")
    zip_paste = st.text_input(
        "Chemin .zip ou base64", value="",
        help="Accepté pour tester sans vérification de licence à l'ingestion. "
             "Ne pas distribuer tel quel : audit_assets(strict=True) avant livraison.",
    )
    st.caption("Budget du run")
    wall_minutes = st.number_input("Temps max (minutes)", min_value=1, max_value=240, value=30)
    token_budget = st.number_input("Tokens max (estimation)", min_value=1000, max_value=1_000_000,
                                   value=200_000, step=1000)
    revision_budget = st.number_input("Révisions max", min_value=0, max_value=5, value=2)
    helpers = st.number_input("Helpers lead en parallèle", min_value=2, max_value=4, value=2)
    settings.max_parallel_helpers = int(helpers)
    st.caption("Orchestration P3 / surveillance P4")
    settings.board_enabled = st.checkbox(
        "Tableau noir (self-claim)", value=True,
        help="Les helpers revendiquent et découpent les tâches sans attendre le lead.",
    )
    settings.max_board_helpers = int(st.number_input(
        "Helpers auto-revendiqués", min_value=2, max_value=12, value=6,
    ))
    settings.monitor_enabled = st.checkbox(
        "Classifier des outils", value=True,
        help="Bloque les commandes de sortie de sandbox et le tampering du journal.",
    )
    settings.monitor_block_on = st.selectbox("Sur blocage", ["helper", "team"], index=0)
    st.caption("Long-horizon P5")
    settings.time_reminders_enabled = st.checkbox(
        "Rappels de temps au lead", value=True,
        help="Le lead reçoit des ordres datés sur le tableau noir avant la fin du budget.",
    )
    settings.time_reminder_count = int(st.number_input(
        "Nombre de rappels", min_value=0, max_value=32, value=12,
    ))
    settings.helper_idle_timeout = int(st.number_input(
        "Helper inactif (minutes)", min_value=1, max_value=120, value=15,
    )) * 60
    st.caption("Mémoire P6")
    settings.hierarchical_memory = st.checkbox(
        "Mémoire hiérarchique", value=True,
        help="Compaction déterministe du journal, contexte borné et pertinent.",
    )
    settings.memory_context_chars = int(st.number_input(
        "Contexte max (caractères)", min_value=512, max_value=40_000, value=6000, step=512,
    ))
    settings.memory_working_events = int(st.number_input(
        "Événements chauds", min_value=5, max_value=500, value=40,
    ))
    budget_kwargs = {
        "max_wall_time": wall_minutes * 60,
        "max_tokens": token_budget,
        "max_revisions": revision_budget,
        "resume": resume,
    }
    info = graph_checkpoint_info(thread_id)
    st.caption(
        f"Checkpoint : `{info['node']}` "
        f"({'à reprendre' if info['pending'] else 'terminé'})"
    )

query = st.text_area("Votre requête", height=120, placeholder="Ex: Crée un jeu de serpent en Python avec tests...")

tab_run, tab_timeline, tab_evidence, tab_long, tab_memory = st.tabs([
    "Run", "Timeline", "Validation / Preuves", "Long-horizon", "Mémoire",
])

image_path = None
zip_path = ""
inputs_dir = Path(tempfile.gettempdir()) / "dbz_agent_inputs"
inputs_dir.mkdir(parents=True, exist_ok=True)

if zip_paste.strip():
    try:
        from src.tools.zip_ingest import resolve_zip_input

        zip_path = resolve_zip_input(zip_paste.strip())
        st.sidebar.caption(f"ZIP prêt : {Path(zip_path).name}")
    except Exception as exc:
        st.sidebar.warning(f"ZIP ignoré : {exc}")

if uploaded is not None:
    tmp = inputs_dir / uploaded.name
    tmp.write_bytes(uploaded.read())
    if tmp.suffix.lower() == ".zip":
        zip_path = str(tmp)
        st.sidebar.caption(f"ZIP prêt : {tmp.name}")
    else:
        image_path = str(tmp)

with tab_run:
    run_btn = st.button("🚀 Lancer", type="primary")
    status = st.empty()
    progress = st.empty()
    final_box = st.empty()

    if run_btn and query.strip():
        full_query = query.strip()
        if stream_mode:
            results_acc = []
            last_state = {}
            for node, update in run_master_stream(
                full_query, thread_id=thread_id, image_path=image_path or "",
                zip_path=zip_path, **budget_kwargs
            ):
                if node == "done":
                    last_state = update if isinstance(update, dict) else {}
                    break
                status.markdown(f"**Étape :** `{node}`")
                if isinstance(update, dict) and "results" in update:
                    results_acc.extend(str(r) for r in update["results"])
                progress.markdown("\n".join(f"- {r[:200]}" for r in results_acc[-8:]))
            final_answer = last_state.get("final_answer", "")
            final_box.markdown("### Réponse finale\n" + (final_answer or "_(aucune)_"))
            st.session_state.last_state = last_state
        else:
            with st.spinner("Les agents travaillent..."):
                try:
                    state = run_master(
                        full_query, thread_id=thread_id, image_path=image_path or "",
                        zip_path=zip_path, **budget_kwargs
                    )
                    st.session_state.last_state = state
                    st.success("Terminé")
                    st.subheader("Plan")
                    st.json(state.get("plan", []))
                    st.subheader("Résultats intermédiaires")
                    for r in state.get("results", []):
                        st.markdown(f"- {str(r)[:500]}")
                    st.subheader("Réponse finale")
                    st.markdown(state.get("final_answer", ""))
                    st.subheader("Review")
                    st.code(str(state.get("review", "")), language="json")
                    if state.get("budget_exceeded"):
                        st.warning("Budget épuisé : " + str(state.get("budget_reason", "")))
                except Exception as exc:
                    st.error(f"Erreur: {exc}")
                    import traceback

                    st.code(traceback.format_exc())
    elif st.session_state.last_state:
        final_box.markdown(
            "### Dernière réponse\n" + str(st.session_state.last_state.get("final_answer", "_(aucune)_"))
        )

with tab_timeline:
    events = tail_events(200)
    if events:
        st.caption(f"{len(events)} derniers événements JSONL (`data/events.jsonl`)")
        rows = [
            {
                "ts": e.get("ts", ""),
                "event": e.get("event", ""),
                "thread": e.get("thread_id", ""),
                "détail": " ".join(f"{k}={v}" for k, v in e.items()
                                   if k not in ("ts", "event", "thread_id"))[:240],
            }
            for e in events
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        st.info("Aucun événement pour l'instant. Lance un run pour alimenter la timeline.")

with tab_evidence:
    state = st.session_state.last_state or {}
    st.subheader("Validation visuelle")
    st.json(state.get("visual_validation", {}) or {})
    st.subheader("Artifacts")
    st.json(state.get("artifacts", []) or [])
    st.subheader("Tableau noir partagé (P3)")
    try:
        from src.orchestrator.graph import memory

        st.code(memory.board_context(thread_id, n=12) or "(vide)", language="text")
        st.subheader("Graphe de preuves (claims)")
        st.json(memory.get_claims(thread_id, n=20))
    except Exception as exc:
        st.caption(f"Tableau noir indisponible : {exc}")
    st.subheader("Audit monitor (P4)")
    st.json(monitor.audit_run(thread_id))

with tab_long:
    st.subheader("Rappels, reprises et helpers inactifs (P5)")
    st.json({
        "reminders_sent": st.session_state.last_state.get("reminders_sent", []),
        "last_reminder_at": st.session_state.last_state.get("last_reminder_at", 0),
    })
    long_events = [
        e for e in tail_events(400)
        if e.get("event") in ("time_reminder", "idle_reassigned",
                              "long_run_pass", "long_run_end", "checkpoint_resumed")
    ]
    if long_events:
        st.dataframe([
            {
                "ts": e.get("ts", ""),
                "event": e.get("event", ""),
                "détail": " ".join(f"{k}={v}" for k, v in e.items()
                                   if k not in ("ts", "event", "thread_id"))[:240],
            }
            for e in long_events
        ], use_container_width=True, hide_index=True)
    else:
        st.info("Aucun rappel ou reprise pour l'instant.")
    st.caption(
        "Session supervisée (hors UI) : "
        "`python scripts/long_run.py --resume --hours 24 --pass-minutes 30`"
    )

with tab_memory:
    st.subheader("Mémoire hiérarchique (P6)")
    st.caption(
        "Working = événements récents, Settled = faits/preuves/tableau noir, "
        "Archived = snapshots compactés une seule fois. Aucun LLM, aucun réseau."
    )
    try:
        from src.memory.hierarchy import HierarchicalMemory

        mem_p6 = HierarchicalMemory()
        st.json(mem_p6.stats(thread_id))
        if st.button("Compacter maintenant"):
            n = mem_p6.compact(thread_id)
            st.success(f"{n} snapshot(s) créé(s).")
            st.rerun()
        snaps = mem_p6.snapshots(thread_id, n=8)
        if snaps:
            st.dataframe([
                {
                    "de": int(s["from_ts"]),
                    "à": int(s["to_ts"]),
                    "événements": ", ".join(
                        f"{k}:{v}" for k, v in sorted(
                            s["counts"].items(), key=lambda kv: kv[1], reverse=True
                        )[:5]
                    ),
                    "faits marquants": " | ".join(s["highlights"][:3])[:240],
                }
                for s in snaps
            ], use_container_width=True, hide_index=True)
        else:
            st.info("Aucun snapshot : le journal est encore dans la fenêtre active.")
        st.subheader("Contexte reconstruit")
        st.code(mem_p6.context(thread_id, query) or "(vide)", language="text")
    except Exception as exc:
        st.caption(f"Mémoire hiérarchique indisponible : {exc}")

st.divider()
st.caption("Modèles: Groq (gratuit) + Ollama local. 100% open source. "
           "Checkpoints SQLite, tableau noir, timeline locale et sandbox Docker.")
