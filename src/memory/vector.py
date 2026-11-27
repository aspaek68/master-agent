"""Magasin vectoriel léger (numpy + sentence-transformers).

Remplace ChromaDB/Qdrant pour éviter les dépendances lourdes (onnxruntime)
incompatibles avec Python 3.15. Persiste en JSON + .npy.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from sentence_transformers import SentenceTransformer

from config.settings import settings


class VectorStore:
    def __init__(self, collection: str = "default", embed_model: str = "all-MiniLM-L6-v2"):
        self.collection = collection
        self.path = Path(settings.chroma_path) / collection
        self.path.mkdir(parents=True, exist_ok=True)
        self.embedder = SentenceTransformer(embed_model)
        self.ids: list[str] = []
        self.docs: list[str] = []
        self.metas: list[dict] = []
        self.vecs: np.ndarray | None = None
        self._load()

    def _embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.embedder.encode(texts, normalize_embeddings=True))

    def _load(self):
        ids_p = self.path / "ids.json"
        docs_p = self.path / "docs.json"
        metas_p = self.path / "metas.json"
        vecs_p = self.path / "vecs.npy"
        if ids_p.exists():
            self.ids = json.loads(ids_p.read_text(encoding="utf-8"))
            self.docs = json.loads(docs_p.read_text(encoding="utf-8"))
            self.metas = json.loads(metas_p.read_text(encoding="utf-8"))
            self.vecs = np.load(vecs_p)

    def _save(self):
        (self.path / "ids.json").write_text(json.dumps(self.ids), encoding="utf-8")
        (self.path / "docs.json").write_text(json.dumps(self.docs, ensure_ascii=False), encoding="utf-8")
        (self.path / "metas.json").write_text(json.dumps(self.metas), encoding="utf-8")
        if self.vecs is not None:
            np.save(self.path / "vecs.npy", self.vecs)

    def add(self, ids: list[str], documents: list[str], metadatas: list[dict] | None = None):
        metadatas = metadatas or [{} for _ in documents]
        new_vecs = self._embed(documents)
        self.ids.extend(ids)
        self.docs.extend(documents)
        self.metas.extend(metadatas)
        if self.vecs is None:
            self.vecs = new_vecs
        else:
            self.vecs = np.vstack([self.vecs, new_vecs])
        self._save()

    def query(self, query_text: str, k: int = 5) -> list[dict[str, Any]]:
        if self.vecs is None or len(self.ids) == 0:
            return []
        q = self._embed([query_text])[0]
        sims = self.vecs @ q
        idx = np.argsort(sims)[::-1][:k]
        out = []
        for i in idx:
            out.append({"id": self.ids[i], "document": self.docs[i], "metadata": self.metas[i], "score": float(sims[i])})
        return out

    def count(self) -> int:
        return len(self.ids)