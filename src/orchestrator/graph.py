"""Orchestrateur LangGraph : reproduit l'orchestration de sous-agents de Fable 5.2."""
from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, StateGraph

from src.agents.analyst import AnalystAgent
from src.agents.assets import AssetsAgent
from src.agents.blender import BlenderAgent
from src.agents.coder import CoderAgent
from src.agents.godot import GodotAgent
from src.agents.modifier import ModifierAgent
from src.agents.planner import PlannerAgent
from src.agents.researcher import ResearcherAgent
from src.agents.reviewer import ReviewerAgent
from src.agents.vision import VisionAgent
from src.agents.writer import WriterAgent
from src.memory.structured import StructuredMemory


class MasterState(TypedDict, total=False):
    query: str
    memory: str
    plan: list[dict]
    current_task: str
    current_agent: str
    results: Annotated[list, operator.add]
    _executed: list
    final_answer: str
    review: str
    verdict: str
    iterations: int


AGENTS = {
    "researcher": ResearcherAgent(),
    "coder": CoderAgent(),
    "godot": GodotAgent(),
    "blender": BlenderAgent(),
    "assets": AssetsAgent(),
    "analyst": AnalystAgent(),
    "vision": VisionAgent(),
    "modifier": ModifierAgent(),
    "writer": WriterAgent(),
    "reviewer": ReviewerAgent(),
}
planner = PlannerAgent()
memory = StructuredMemory()


def load_memory(state: MasterState) -> MasterState:
    facts = memory.search_facts()
    txt = "\n".join(f"- {f['key']}: {f['value']}" for f in facts[:20])
    # Ajouter les recettes/outils mémorisés pertinents (inspiré d'ocagent)
    try:
        from src.memory.tool_memory import ToolMemory

        tm = ToolMemory()
        ctx = tm.context_for(state.get("query", ""), k=3)
        if ctx:
            txt = (txt + "\n" + ctx).strip()
    except Exception:
        pass
    return {"memory": txt}


def plan(state: MasterState) -> MasterState:
    out = planner.run(state)
    plan_list = out.get("plan", [])
    # Recette garantie pour la reproduction 2.5HD : le LLM propose, mais on
    # impose les 2 seules étapes utiles (capture/upscale puis Godot/EXE).
    q = str(state.get("query", "")).lower()
    if "2.5hd" in q or ("hyper dimension" in q and ("recr" in q or "reprodu" in q)):
        plan_list = [
            {
                "id": 1,
                "task": (
                    "Capturer les vrais écrans SNES avec capture_snes_emulation_assets(rom_path="
                    "'E:\\RetroBat\\roms\\snes\\Dragon Ball Z - Hyper Dimension.zip', "
                    "output_dir='C:\\Users\\guillaume\\Desktop\\DBZ_HyperDimension_2_5D\\reference\\emulation') "
                    "puis upscaler arena.png, fighter.png et fighter2.png en x4 avec upscale_image "
                    "ou upscale_directory (realesrgan-x4plus-anime)."
                ),
                "agent": "assets",
                "depends_on": [],
            },
            {
                "id": 2,
                "task": (
                    "Assembler et exporter le prototype 2.5HD avec build_snes_25d_game("
                    "rom_path='E:\\RetroBat\\roms\\snes\\Dragon Ball Z - Hyper Dimension.zip', "
                    "project_dir='C:\\Users\\guillaume\\Desktop\\DBZ_HyperDimension_2_5D', "
                    "exe_path='C:\\Users\\guillaume\\Desktop\\DBZ_HyperDimension_2_5D.exe', scale=4)."
                ),
                "agent": "godot",
                "depends_on": [1],
            },
        ]
    # persiste la tâche
    try:
        memory.log_task(state["query"], plan_list, "", "running")
    except Exception:
        pass
    return {"plan": plan_list, "iterations": 0}


def route_next(state: MasterState) -> str:
    plan_list = state.get("plan", [])
    done_ids = set()
    # on considère une tâche faite si son agent a déjà produit un résultat récent
    results = state.get("results", [])
    # simple : prendre la première tâche non exécutée
    executed = state.get("_executed", [])
    for t in plan_list:
        if t["id"] not in executed:
            return "execute"
    return "synthesize"


def execute_task(state: MasterState) -> MasterState:
    plan_list = state.get("plan", [])
    executed = state.get("_executed", [])
    # trouver la prochaine tâche
    target = None
    for t in plan_list:
        if t["id"] not in executed:
            target = t
            break
    if target is None:
        return {}
    agent_name = target.get("agent", "writer")
    agent = AGENTS.get(agent_name, AGENTS["writer"])
    sub_state = dict(state)
    sub_state["current_task"] = target["task"]
    sub_state["current_agent"] = agent_name
    out = agent.run(sub_state)
    executed = executed + [target["id"]]
    updates = {"_executed": executed, "iterations": state.get("iterations", 0) + 1,
               "current_agent": agent_name}
    if "results" in out:
        updates["results"] = out["results"]
    if "final_answer" in out:
        updates["final_answer"] = out["final_answer"]
    return updates


def synthesize(state: MasterState) -> MasterState:
    # si pas de final_answer, le writer la produit
    if not state.get("final_answer"):
        out = AGENTS["writer"].run(state)
        return {"final_answer": out.get("final_answer", ""), "results": out.get("results", [])}
    return {}


def review(state: MasterState) -> MasterState:
    out = AGENTS["reviewer"].run(state)
    return {"review": out.get("review", ""), "verdict": out.get("verdict", "ok")}


def should_revise(state: MasterState) -> str:
    if state.get("verdict") == "revise" and state.get("iterations", 0) < 2:
        return "revise"
    return "end"


def revise(state: MasterState) -> MasterState:
    # relance le writer avec les suggestions du reviewer
    sug = state.get("review", "")
    task = state["query"] + f"\n\n[REVISION DEMANDÉE]\n{sug}"
    st = dict(state)
    st["current_task"] = task
    out = AGENTS["writer"].run(st)
    return {"final_answer": out.get("final_answer", state.get("final_answer", "")), "iterations": state.get("iterations", 0) + 1}


def build_graph(interrupt_before: list[str] | None = None, checkpointer=None):
    g = StateGraph(MasterState)
    g.add_node("load_memory", load_memory)
    g.add_node("plan", plan)
    g.add_node("execute", execute_task)
    g.add_node("synthesize", synthesize)
    g.add_node("review", review)
    g.add_node("revise", revise)

    g.set_entry_point("load_memory")
    g.add_edge("load_memory", "plan")
    g.add_conditional_edges("plan", route_next, {"execute": "execute", "synthesize": "synthesize"})
    # boucle d'exécution des tâches
    g.add_conditional_edges("execute", route_next, {"execute": "execute", "synthesize": "synthesize"})
    g.add_edge("synthesize", "review")
    g.add_conditional_edges("review", should_revise, {"revise": "revise", "end": END})
    g.add_edge("revise", "review")
    kwargs = {}
    if interrupt_before:
        kwargs["interrupt_before"] = interrupt_before
    if checkpointer is not None:
        kwargs["checkpointer"] = checkpointer
    return g.compile(**kwargs)


def run_master(query: str, enable_tracing: bool = False, thread_id: str = "default") -> dict:
    if enable_tracing:
        try:
            from src.observability.tracing import setup_tracing

            setup_tracing()
        except Exception:
            pass
    # Charger l'historique de conversation (mémoire persistante)
    try:
        from src.memory.structured import StructuredMemory

        mem = StructuredMemory()
        history = mem.get_conversation(thread_id, n=10)
        ctx = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history)
    except Exception:
        ctx = ""
        mem = None
    app = build_graph()
    state = app.invoke({"query": query, "results": [], "memory": ctx})
    # Sauvegarder la conversation
    try:
        if mem is None:
            from src.memory.structured import StructuredMemory

            mem = StructuredMemory()
        mem.add_message(thread_id, "user", query)
        mem.add_message(thread_id, "assistant", state.get("final_answer", "")[:2000])
    except Exception:
        pass
    return state


def run_master_hitl(query, approve_fn=None, thread_id='default'):
    from langgraph.checkpoint.memory import MemorySaver
    cp = MemorySaver()
    app = build_graph(interrupt_before=['review'], checkpointer=cp)
    config = {'configurable': {'thread_id': thread_id}}
    try:
        from src.memory.structured import StructuredMemory
        mem = StructuredMemory()
        history = mem.get_conversation(thread_id, n=10)
        ctx = chr(10).join(f"{m['role']}: {m['content'][:300]}" for m in history)
    except Exception:
        ctx = ''
        mem = None
    state = app.invoke({'query': query, 'results': [], 'memory': ctx}, config=config)
    if approve_fn is None:
        approve_fn = lambda s: True
    approved = approve_fn(state)
    if approved:
        state = app.invoke(None, config=config)
    else:
        state['verdict'] = 'rejected'
    try:
        if mem is None:
            from src.memory.structured import StructuredMemory
            mem = StructuredMemory()
        mem.add_message(thread_id, 'user', query)
        mem.add_message(thread_id, 'assistant', state.get('final_answer', '')[:2000])
    except Exception:
        pass
    return state


def run_master_hitl(query, approve_fn=None, thread_id='default'):
    from langgraph.checkpoint.memory import MemorySaver
    cp = MemorySaver()
    app = build_graph(interrupt_before=['review'], checkpointer=cp)
    config = {'configurable': {'thread_id': thread_id}}
    try:
        from src.memory.structured import StructuredMemory
        mem = StructuredMemory()
        history = mem.get_conversation(thread_id, n=10)
        ctx = chr(10).join(f"{m['role']}: {m['content'][:300]}" for m in history)
    except Exception:
        ctx = ''
        mem = None
    state = app.invoke({'query': query, 'results': [], 'memory': ctx}, config=config)
    if approve_fn is None:
        approve_fn = lambda s: True
    approved = approve_fn(state)
    if approved:
        state = app.invoke(None, config=config)
    else:
        state['verdict'] = 'rejected'
    try:
        if mem is None:
            from src.memory.structured import StructuredMemory
            mem = StructuredMemory()
        mem.add_message(thread_id, 'user', query)
        mem.add_message(thread_id, 'assistant', state.get('final_answer', '')[:2000])
    except Exception:
        pass
    return state


def run_master_stream(query: str, thread_id: str = "default"):
    """Version streaming : yield (node, update) a chaque etape."""
    try:
        from src.memory.structured import StructuredMemory

        mem = StructuredMemory()
        history = mem.get_conversation(thread_id, n=10)
        ctx = "\\n".join(f"{m['role']}: {m['content'][:300]}" for m in history)
    except Exception:
        ctx = ""
        mem = None
    app = build_graph()
    final_state = {}
    for event in app.stream({"query": query, "results": [], "memory": ctx}, stream_mode="updates"):
        for node, update in event.items():
            yield (node, update)
            if isinstance(update, dict):
                final_state.update(update)
    # Sauvegarder
    try:
        if mem is None:
            from src.memory.structured import StructuredMemory

            mem = StructuredMemory()
        mem.add_message(thread_id, "user", query)
        mem.add_message(thread_id, "assistant", final_state.get("final_answer", "")[:2000])
    except Exception:
        pass
    yield ("done", final_state)