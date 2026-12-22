"""Small helpers for writing markdown reports."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd


def md_table(df: pd.DataFrame) -> str:
    header = "| " + " | ".join(map(str, df.columns)) + " |"
    divider = "| " + " | ".join("---" for _ in df.columns) + " |"
    rows = [
        "| " + " | ".join("" if pd.isna(v) else str(v) for v in r) + " |"
        for r in df.itertuples(index=False)
    ]
    return "\n".join([header, divider, *rows])


def write_report(path: Path, title: str, sections: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    text = "\n\n".join([f"# {title}", f"*Written by `sfp` on {stamp}.*", *sections]) + "\n"
    path.write_text(text, encoding="utf-8")
