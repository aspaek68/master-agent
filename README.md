# 🧠 Master Agent — "Claude Fable 5.2" Open Source

Plateforme multi-agents open source visant à reproduire les capacités de Claude Fable 5.2
(reasoning profond, orchestration de sous-agents, mémoire longue, vision, coding continu)
avec des outils 100 % gratuits : Ollama, LangGraph, ChromaDB, Groq (free tier), etc.

## Stack
- LLM local : Ollama (DeepSeek-R1, Qwen 2.5, Llama 3.2 Vision)
- LLM cloud gratuit : Groq (Llama 3.3 70B), Hugging Face Inference
- Orchestration : LangGraph
- Mémoire : ChromaDB (vectoriel) + SQLite (structuré)
- UI : Streamlit
- Sandbox code : Docker

## Installation
```bash
pip install -r requirements.txt
ollama pull deepseek-r1:14b
ollama pull qwen2.5-coder:14b
ollama pull qwen2.5vl:7b
ollama pull nomic-embed-text
streamlit run src/ui/app.py
```

## Structure
Voir `src/`. Chaque agent = un module dans `src/agents/`. L'orchestrateur LangGraph est dans `src/orchestrator/graph.py`.

## Cas d'usage
- Codeur de jeux continu (génération + tests + itération)
- Recherche approfondie
- Analyse de données
- Génération de contenu

## Licence
MIT — tout est open source.