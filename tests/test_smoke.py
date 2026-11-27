"""Tests de fumée."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.memory.structured import StructuredMemory
from src.memory.vector import VectorStore
from src.tools.code_exec import run_python


def test_sqlite_memory():
    m = StructuredMemory(db_path=":memory:")
    m.set_fact("lang", "python")
    assert m.get_fact("lang") == "python"


def test_vector_store():
    vs = VectorStore(collection="test_smoke")
    vs.add(["a", "b"], ["chaton mignon", "voiture rapide"])
    res = vs.query("animal", k=1)
    assert len(res) == 1
    assert "chaton" in res[0]["document"]


def test_run_python():
    out = run_python.invoke({"code": "print(2+2)"})
    assert "4" in out