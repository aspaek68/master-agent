# Déploiement (coût ≈ 0)

## Option A — Local (déjà fait)
Ollama + Python. Voir README.

## Option B — Oracle Cloud Free Tier (recommandé, gratuit à vie)
1. Créer un compte Oracle Cloud (https://cloud.oracle.com) — carte requise mais non débitée.
2. Créer une instance ARM (Ampere A1) : 4 cores, 24 GB RAM, 200 GB stockage — dans le free tier.
3. SSH dans l'instance, installer Docker + Ollama :
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ollama pull deepseek-r1:14b
   ```
4. Cloner ce repo, `pip install -r requirements.txt`, lancer `python main.py --ui` avec `nohup` ou systemd.
5. Ouvrir le port 8501 (Streamlit) dans les Security Lists.

## Option C — Docker Compose (sur n'importe quel VPS)
```bash
docker compose up -d
# puis dans le conteneur ou sur l'hôte :
pip install -r requirements.txt
python main.py --ui
```

## Option D — Hugging Face Spaces (gratuit, pour la démo)
1. Créer un Space Docker sur https://huggingface.co/spaces
2. Pousser ce repo (avec un Dockerfile basé sur python:3.12)
3. L'UI Streamlit tourne gratuitement (CPU).

## Variables d'environnement importantes
Voir `.env.example`. Pour Groq (gratuit, 30 req/min) : https://console.groq.com → créer une clé → `GROQ_API_KEY=...` dans `.env`.

## Observabilité
Lancer Phoenix : `python -c "import phoenix as px; px.launch_app()"` puis ouvrir http://localhost:6006.
Activer le tracing dans le code : `run_master(query, enable_tracing=True)`.

## Fine-tuning (optionnel)
Voir `scripts/finetune.py` (Linux + GPU CUDA requis).