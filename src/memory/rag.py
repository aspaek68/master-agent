"""Pipeline RAG : ingestion de documents → chunks → embeddings → retrieval."""
from __future__ import annotations

import re
from pathlib import Path

from src.memory.vector import VectorStore


def chunk_text(text: str, size: int = 512, overlap: int = 64) -> list[str]:
    words = text.split()
    chunks = []
    i = 0
    while i < len(words):
        chunk = " ".join(words[i : i + size])
        if chunk.strip():
            chunks.append(chunk)
        i += size - overlap
    return chunks


def ingest_file(path: str, collection: str = "docs") -> int:
    p = Path(path)
    text = ""
    if p.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(p))
            text = "\n".join(pg.extract_text() or "" for pg in reader.pages)
        except Exception as e:
            text = f"[erreur pdf: {e}]"
    else:
        text = p.read_text(encoding="utf-8", errors="ignore")
    chunks = chunk_text(text)
    vs = VectorStore(collection=collection)
    ids = [f"{p.name}_{i}" for i in range(len(chunks))]
    vs.add(ids, chunks, [{"source": str(p), "chunk": i} for i in range(len(chunks))])
    return len(chunks)


def retrieve(collection: str, query: str, k: int = 5) -> str:
    vs = VectorStore(collection=collection)
    res = vs.query(query, k=k)
    if not res:
        return ""
    return "\n\n---\n\n".join(f"[{r['metadata'].get('source','?')}] {r['document']}" for r in res)