"""Interface Streamlit pour le Master Agent (streaming + upload d'images)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st

from src.orchestrator.graph import run_master, run_master_stream

st.set_page_config(page_title="Master Agent", page_icon="🧠", layout="wide")
st.title("🧠 Master Agent — inspiré de Claude Fable 5.2")

if "history" not in st.session_state:
    st.session_state.history = []
if "thread_id" not in st.session_state:
    st.session_state.thread_id = "default"

with st.sidebar:
    st.header("Options")
    thread_id = st.text_input("Thread ID", value=st.session_state.thread_id)
    st.session_state.thread_id = thread_id
    stream_mode = st.checkbox("Streaming", value=True)
    uploaded = st.file_uploader("Image (optionnel)", type=["png", "jpg", "jpeg", "webp"])
    st.caption("Budget du run (P0)")
    wall_minutes = st.number_input("Temps max (minutes)", min_value=1, max_value=240, value=30)
    token_budget = st.number_input("Tokens max (estimation)", min_value=1000, max_value=1_000_000,
                                   value=200_000, step=1000)
    revision_budget = st.number_input("Révisions max", min_value=0, max_value=5, value=2)
    budget_kwargs = {
        "max_wall_time": wall_minutes * 60,
        "max_tokens": token_budget,
        "max_revisions": revision_budget,
    }

query = st.text_area("Votre requête", height=120, placeholder="Ex: Crée un jeu de serpent en Python avec tests...")

col1, col2 = st.columns([1, 4])
with col1:
    run_btn = st.button("🚀 Lancer", type="primary")

if run_btn and query.strip():
    image_path = None
    if uploaded is not None:
        tmp = Path(tempfile.gettempdir()) / uploaded.name
        tmp.write_bytes(uploaded.read())
        image_path = str(tmp)

    full_query = query.strip()

    status = st.empty()
    progress = st.empty()
    final_box = st.empty()

    if stream_mode:
        results_acc = []
        final_answer = ""
        for node, update in run_master_stream(
            full_query, thread_id=thread_id, image_path=image_path or "", **budget_kwargs
        ):
            if node == "done":
                final_answer = update.get("final_answer", "")
                break
            status.markdown(f"**Étape :** `{node}`")
            if isinstance(update, dict) and "results" in update:
                results_acc.extend(update["results"])
            progress.markdown("\n".join(f"- {r[:200]}" for r in results_acc[-8:]))
        final_box.markdown("### Réponse finale\n" + (final_answer or "_(aucune)_"))
        validation = (final_state or {}).get("visual_validation", {})
        if validation:
            st.subheader("Validation visuelle")
            st.json(validation)
    else:
        with st.spinner("Les agents travaillent..."):
            try:
                state = run_master(
                    full_query, thread_id=thread_id, image_path=image_path or "", **budget_kwargs
                )
                st.success("Terminé")
                st.subheader("Plan")
                st.json(state.get("plan", []))
                st.subheader("Résultats intermédiaires")
                for r in state.get("results", []):
                    st.markdown(f"- {r[:500]}")
                st.subheader("Réponse finale")
                st.markdown(state.get("final_answer", ""))
                st.subheader("Review")
                st.code(state.get("review", ""), language="json")
                if state.get("visual_validation"):
                    st.subheader("Validation visuelle")
                    st.json(state["visual_validation"])
                if state.get("budget_exceeded"):
                    st.warning("Budget épuisé : " + state.get("budget_reason", ""))
            except Exception as e:
                st.error(f"Erreur: {e}")
                import traceback

                st.code(traceback.format_exc())

st.divider()
st.caption("Modèles: Groq (gratuit) + Ollama local. 100% open source. Mémoire persistante par thread_id.")