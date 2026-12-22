"""Connecting to Snowflake and running SQL, one statement at a time.

The connection is read from ~/.snowflake/connections.toml (key-pair
authentication), so no secret is ever written in code or in this repository.
"""

from __future__ import annotations

import io
import logging
from contextlib import contextmanager

import pandas as pd

from .config import Settings

log = logging.getLogger(__name__)

ALLOW_ERROR = "-- allow-error"


def connect(settings: Settings):
    import snowflake.connector

    return snowflake.connector.connect(connection_name=settings.connection)


@contextmanager
def query_tag(conn, tag: str):
    """Label every query in the block, so cost and time can be traced to a step."""
    conn.cursor().execute(f"ALTER SESSION SET QUERY_TAG = 'sfp:{tag}'")
    try:
        yield
    finally:
        conn.cursor().execute("ALTER SESSION UNSET QUERY_TAG")


def statements(sql: str) -> list[str]:
    """Split SQL into statements, keeping comments and $$ blocks intact."""
    from snowflake.connector.util_text import split_statements

    return [s for s, _ in split_statements(io.StringIO(sql), remove_comments=False) if s.strip()]


def run(conn, sql: str, label: str = "") -> list[list]:
    """Run each statement. A statement marked `-- allow-error` may fail harmlessly."""
    results = []
    for stmt in statements(sql):
        cur = conn.cursor()
        try:
            cur.execute(stmt)
            results.append(cur.fetchall() if cur.description else [])
        except Exception as err:
            if ALLOW_ERROR in stmt:
                log.info("Skipped (allowed): %s", str(err).splitlines()[0])
                results.append([])
                continue
            first = next(
                (ln for ln in stmt.splitlines() if ln.strip() and not ln.strip().startswith("--")),
                "",
            )
            raise RuntimeError(f"{label}: failed at `{first.strip()[:100]}`: {err}") from err
    log.info("%s: %d statements", label or "sql", len(results))
    return results


def query(conn, sql: str) -> pd.DataFrame:
    cur = conn.cursor()
    cur.execute(sql)
    df = cur.fetch_pandas_all()
    df.columns = [c.lower() for c in df.columns]
    return df


def scalar(conn, sql: str):
    cur = conn.cursor()
    cur.execute(sql)
    row = cur.fetchone()
    return row[0] if row else None


def use(conn, settings: Settings, role: str | None = None) -> None:
    run(
        conn,
        f"USE ROLE {role or settings.engineer_role};\n"
        f"USE WAREHOUSE {settings.warehouse};\n"
        f"USE DATABASE {settings.database};",
        "context",
    )
