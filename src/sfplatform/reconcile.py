"""Reconciliation: does Snowflake produce exactly what a second engine produces?

The same portable SQL is run on DuckDB, on the same files, on this machine.
Every row of every analysis table is then compared, column by column. Agreement
shows that the load, the SQL and the platform add no error of their own.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from . import sf, sqlrunner
from .config import RECONCILED_TABLES, Paths, Settings
from .report import md_table, write_report

log = logging.getLogger(__name__)

IGNORED_COLUMNS = {"scored_at", "model_version"}


def build_reference(paths: Paths, s: Settings, scoring: str | None = None) -> Path:
    """Run the portable SQL on DuckDB over the local files."""
    from learning_analytics.load import load_raw

    paths.reference.parent.mkdir(parents=True, exist_ok=True)
    if paths.reference.exists():
        paths.reference.unlink()
    with duckdb.connect(str(paths.reference)) as con:
        load_raw(con, paths.data_dir)
        for name, sql in sqlrunner.read("transform", s.template_vars()):
            log.info("DuckDB: %s", name)
            con.execute(sql)
        if scoring:
            con.execute(scoring)
    return paths.reference


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [c.lower() for c in df.columns]
    for col in df.columns:
        if pd.api.types.is_bool_dtype(df[col]):
            df[col] = df[col].astype(int)  # True/False and 1/0 compare equal
        elif df[col].dtype == object:
            converted = pd.to_numeric(df[col], errors="coerce")
            # Decimal values from Snowflake arrive as objects: make them numbers.
            if converted.notna().sum() == df[col].notna().sum() and df[col].notna().any():
                if not df[col].dropna().map(lambda v: isinstance(v, str)).any():
                    df[col] = converted
    return df.drop(columns=[c for c in df.columns if c in IGNORED_COLUMNS])


def compare(
    a: pd.DataFrame, b: pd.DataFrame, keys: list[str], rtol: float = 1e-9, atol: float = 1e-9
) -> dict:
    """Row and cell differences between two versions of one table."""
    a, b = _normalise(a), _normalise(b)
    result = {
        "rows_a": len(a),
        "rows_b": len(b),
        "columns": 0,
        "only_a": 0,
        "only_b": 0,
        "cells_compared": 0,
        "cells_different": 0,
        "worst_column": "",
        "max_difference": 0.0,
    }
    if set(a.columns) != set(b.columns):
        result["worst_column"] = "column sets differ: " + ", ".join(
            sorted(set(a.columns) ^ set(b.columns))
        )
        result["cells_different"] = -1
        return result
    for k in keys:  # keys compared as text, so 1 and 1.0 match
        a[k] = a[k].astype(str)
        b[k] = b[k].astype(str)
    merged = a.merge(b, on=keys, how="outer", suffixes=("_a", "_b"), indicator=True)
    result["only_a"] = int((merged["_merge"] == "left_only").sum())
    result["only_b"] = int((merged["_merge"] == "right_only").sum())
    both = merged[merged["_merge"] == "both"]
    worst, worst_n = "", 0
    for col in [c for c in a.columns if c not in keys]:
        x, y = both[f"{col}_a"], both[f"{col}_b"]
        if (
            pd.api.types.is_numeric_dtype(x)
            and pd.api.types.is_numeric_dtype(y)
            and not (pd.api.types.is_bool_dtype(x) or pd.api.types.is_bool_dtype(y))
        ):
            xf, yf = x.astype(float).to_numpy(), y.astype(float).to_numpy()
            same = np.isclose(xf, yf, rtol=rtol, atol=atol, equal_nan=True)
            if (~same).any():
                gap = np.nanmax(np.abs(xf[~same] - yf[~same]))
                result["max_difference"] = max(result["max_difference"], float(gap))
        else:
            xs = x.map(lambda v: "<NULL>" if pd.isna(v) else str(v))
            ys = y.map(lambda v: "<NULL>" if pd.isna(v) else str(v))
            same = (xs == ys).to_numpy()
        n_diff = int((~same).sum())
        result["cells_compared"] += len(same)
        result["cells_different"] += n_diff
        if n_diff > worst_n:
            worst, worst_n = col, n_diff
        result["columns"] += 1
    result["worst_column"] = worst
    return result


def reconcile(conn, s: Settings, paths: Paths, scoring: str | None = None) -> pd.DataFrame:
    build_reference(paths, s, scoring)
    tables = dict(RECONCILED_TABLES)
    if scoring:
        tables["scoring.risk_scores"] = ["code_module", "code_presentation", "id_student"]
    sf.use(conn, s)
    rows = []
    with (
        duckdb.connect(str(paths.reference), read_only=True) as ref,
        sf.query_tag(conn, "reconcile"),
    ):
        for table, keys in tables.items():
            snow = sf.query(conn, f"SELECT * FROM {table}")
            duck = ref.execute(f"SELECT * FROM {table}").df()
            out = compare(snow, duck, keys)
            rows.append(
                {
                    "table": table,
                    **out,
                    "identical": out["only_a"] == 0
                    and out["only_b"] == 0
                    and out["cells_different"] == 0,
                }
            )
            log.info("%s: %s", table, "identical" if rows[-1]["identical"] else "DIFFERENT")
    table = pd.DataFrame(rows).rename(
        columns={
            "rows_a": "rows_snowflake",
            "rows_b": "rows_duckdb",
            "only_a": "only_in_snowflake",
            "only_b": "only_in_duckdb",
        }
    )
    n_cells = int(table["cells_compared"].sum())
    write_report(
        paths.reports / "reconciliation.md",
        "Reconciliation: Snowflake against DuckDB",
        [
            "The same SQL files were run on Snowflake (in the cloud) and on DuckDB (on this "
            "machine), over the same source files. Every row was matched on its key and "
            "every cell compared: text exactly, numbers within a relative tolerance of 1e-9.",
            md_table(table),
            f"**{int(table['identical'].sum())} of {len(table)} tables identical; "
            f"{n_cells:,} cells compared.**",
        ],
    )
    return table
