"""Render SQL templates and run them on Snowflake or DuckDB.

Templates use `{{name}}` placeholders, filled from `Settings.template_vars()`.
A placeholder that is not filled is an error, so a typo never reaches the
database.
"""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path

from .config import SQL_DIR

log = logging.getLogger(__name__)

PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def render(text: str, variables: dict[str, str]) -> str:
    missing = sorted({m for m in PLACEHOLDER.findall(text) if m not in variables})
    if missing:
        raise KeyError(f"SQL template needs values for: {', '.join(missing)}")
    return PLACEHOLDER.sub(lambda m: variables[m.group(1)], text)


def sql_files(folder: str) -> list[Path]:
    """The SQL files in one folder of the package, in name order."""
    files = sorted((SQL_DIR / folder).glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"No SQL files in {SQL_DIR / folder}")
    return files


def read(folder: str, variables: dict[str, str]) -> list[tuple[str, str]]:
    return [(p.name, render(p.read_text(encoding="utf-8"), variables)) for p in sql_files(folder)]


def run_snowflake(conn, sql: str, label: str = "") -> list[list]:
    """Run every statement in `sql` on Snowflake. Returns the rows of each statement.

    The connector splits the text into statements, including Snowflake
    Scripting blocks between $$ markers.
    """
    results = []
    for cursor in conn.execute_stream(io.StringIO(sql), remove_comments=True):
        try:
            results.append(cursor.fetchall())
        except Exception:  # statements with no result set
            results.append([])
    log.info("Ran %d statements%s", len(results), f" ({label})" if label else "")
    return results


def run_duckdb(con, sql: str) -> None:
    con.execute(sql)
