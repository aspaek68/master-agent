"""Outils d'analyse de données (DuckDB + pandas)."""
from __future__ import annotations

from langchain_core.tools import tool


@tool
def analyze_csv(path: str, query: str) -> str:
    """Analyse un CSV avec DuckDB. `query` est du SQL sur la table 'df'."""
    try:
        import duckdb
        import pandas as pd

        df = pd.read_csv(path)
        con = duckdb.connect()
        con.register("df", df)
        res = con.execute(query).fetchdf()
        return res.to_string(index=False)[:8000]
    except Exception as e:
        return f"Erreur: {e}"


@tool
def describe_csv(path: str) -> str:
    """Décrit un CSV (colonnes, types, stats)."""
    try:
        import pandas as pd

        df = pd.read_csv(path)
        return f"Shape: {df.shape}\n\nColumns: {list(df.columns)}\n\n{df.describe(include='all').to_string()[:4000]}"
    except Exception as e:
        return f"Erreur: {e}"