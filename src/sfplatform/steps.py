"""The platform's steps, from an empty account to a governed, automated pipeline.

Each step writes a short report to `reports/`, so what happened in the
account is recorded next to the code that did it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import sf, sqlrunner
from .config import RAW_FILES, SQL_DIR, Paths, Settings
from .model_export import (
    LinearSpec,
    extract_spec,
    load_model,
    risk_sql,
    score_sql,
    udf_arguments,
    udf_sql,
)
from .report import md_table, write_report

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# Setup and load
# ---------------------------------------------------------------------
def setup(conn, s: Settings) -> None:
    for name, sql in sqlrunner.read("setup", s.template_vars()):
        sf.run(conn, sql, name)


def _file_facts(path: Path) -> tuple[int, str]:
    """Data rows (lines minus the header) and SHA-256 of a CSV file."""
    digest, lines = hashlib.sha256(), 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
            lines += chunk.count(b"\n")
    return lines - 1, digest.hexdigest()


def load(conn, s: Settings, paths: Paths) -> pd.DataFrame:
    data_dir = paths.data_dir
    missing = [f for f in RAW_FILES.values() if not (data_dir / f).exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing in {data_dir}: {', '.join(missing)}. Run `lap download` in "
            "learning-analytics-pipeline, or set SFP_DATA_DIR."
        )
    for name, sql in sqlrunner.read("load", s.template_vars()):
        sf.run(conn, sql, name)

    rows = []
    with sf.query_tag(conn, "load"):
        for table, filename in RAW_FILES.items():
            path = (data_dir / filename).resolve()
            n_lines, sha = _file_facts(path)
            cur = conn.cursor()
            cur.execute(
                f"PUT 'file://{path.as_posix()}' @raw.oulad_stage "
                "AUTO_COMPRESS = TRUE OVERWRITE = TRUE PARALLEL = 8"
            )
            cur.execute(
                f"COPY INTO raw.{table} FROM @raw.oulad_stage "
                f"FILES = ('{filename}.gz') ON_ERROR = ABORT_STATEMENT"
            )
            result = cur.fetchone()
            loaded = sf.scalar(conn, f"SELECT count(*) FROM raw.{table}")
            rows.append(
                {
                    "table": f"raw.{table}",
                    "file": filename,
                    "sha256": sha[:16] + "...",
                    "rows_in_file": n_lines,
                    "rows_loaded": loaded,
                    "copy_status": result[1] if result else "",
                    "match": n_lines == loaded,
                }
            )
            log.info("raw.%s: %s rows", table, f"{loaded:,}")
    table = pd.DataFrame(rows)
    write_report(
        paths.reports / "load.md",
        "Load report",
        [
            "Each file was uploaded to an internal stage and loaded with COPY INTO "
            "(ON_ERROR = ABORT_STATEMENT, so a single bad row stops the load). Row "
            "counts are checked against the number of data lines in each file.",
            md_table(table),
        ],
    )
    if not table["match"].all():
        raise RuntimeError("Loaded row counts differ from the files: see reports/load.md")
    return table


# ---------------------------------------------------------------------
# Transform and score
# ---------------------------------------------------------------------
def transform_sql(s: Settings) -> list[tuple[str, str]]:
    return sqlrunner.read("transform", s.template_vars())


def build(conn, s: Settings) -> None:
    sf.use(conn, s)
    with sf.query_tag(conn, "build"):
        for name, sql in transform_sql(s):
            start = time.perf_counter()
            sf.run(conn, sql, name)
            log.info("%s in %.1f s", name, time.perf_counter() - start)


def model_spec(paths: Paths) -> tuple[LinearSpec, dict]:
    model, calibrator, meta = load_model(paths.model_dir)
    return extract_spec(model, calibrator), meta


def scoring_sql(spec: LinearSpec, meta: dict) -> str:
    thresholds = meta["module_thresholds"]
    rows = ", ".join(f"('{m}', {float(t)!r})" for m, t in sorted(thresholds.items()))
    variables = {
        "threshold_rows": rows,
        "overall_threshold": repr(float(meta["threshold"])),
        "score_expr": score_sql(spec),
        "risk_expr": risk_sql(spec, "s.score"),
        "model_version": f"{meta['model_name']} {meta['trained_at']}",
        "capacity_pct": str(round(100 * meta["capacity"])),
    }
    text = (SQL_DIR / "score" / "01_risk_scores.sql").read_text(encoding="utf-8")
    return sqlrunner.render(text, variables)


def _scores_with_snowpark(conn, spec: LinearSpec) -> pd.DataFrame:
    """Features, SQL scores and UDF scores, joined with the Snowpark DataFrame API."""
    from snowflake.snowpark import Session
    from snowflake.snowpark.functions import call_function, col

    session = Session.builder.configs({"connection": conn}).create()
    keys = ["CODE_MODULE", "CODE_PRESENTATION", "ID_STUDENT"]
    features = session.table("scoring.features")
    scores = session.table("scoring.risk_scores").select(
        *keys, col("SCORE").alias("SQL_SCORE"), col("FLAGGED")
    )
    udf_args = [col(a.upper()) for a, _ in udf_arguments(spec)]
    joined = features.join(scores, keys).with_column(
        "UDF_SCORE", call_function("scoring.risk_score_udf", *udf_args)
    )
    df = joined.to_pandas()
    df.columns = [c.lower() for c in df.columns]
    return df


def score(conn, s: Settings, paths: Paths) -> pd.DataFrame:
    """Score in SQL and in a Python UDF, and check both against scikit-learn."""
    spec, meta = model_spec(paths)
    model, _, _ = load_model(paths.model_dir)
    paths.reports.mkdir(parents=True, exist_ok=True)
    (paths.reports / "model_spec.json").write_text(spec.to_json(), encoding="utf-8")

    sf.use(conn, s)
    with sf.query_tag(conn, "score"):
        sf.run(conn, scoring_sql(spec, meta), "risk scores")
        sf.run(conn, udf_sql(spec), "python udf")
        df = _scores_with_snowpark(conn, spec)

    features = meta["numeric_features"] + meta["categorical_features"]
    X = df[features].copy()
    for col in meta["numeric_features"]:
        X[col] = pd.to_numeric(X[col], errors="coerce").astype(float)
    sk = model.predict_proba(X)[:, 1]
    diff_sql = np.abs(df["sql_score"].astype(float) - sk)
    diff_udf = np.abs(df["udf_score"].astype(float) - sk)
    flagged = df.groupby("code_presentation")["flagged"].mean().round(3).reset_index()
    parity = pd.DataFrame(
        [
            {
                "implementation": "SQL expression",
                "students": len(df),
                "max_abs_difference": f"{diff_sql.max():.2e}",
                "mean_abs_difference": f"{diff_sql.mean():.2e}",
            },
            {
                "implementation": "Python UDF",
                "students": len(df),
                "max_abs_difference": f"{diff_udf.max():.2e}",
                "mean_abs_difference": f"{diff_udf.mean():.2e}",
            },
        ]
    )
    write_report(
        paths.reports / "scoring.md",
        "Scoring in the warehouse",
        [
            f"Model: {meta['model_name']}, trained {meta['trained_at']}, compiled from the "
            "fitted scikit-learn pipeline (`model_spec.json`). Scores were computed in Snowflake "
            "two ways and compared with scikit-learn's own predictions on the same features, "
            "pulled out of Snowflake.",
            "## Agreement with scikit-learn",
            md_table(parity),
            "Differences of the order of 1e-16 are floating-point rounding: the three "
            "implementations compute the same model.",
            "## Share of students flagged, by presentation",
            "The thresholds were set to flag the top 20% of each module across all cohorts, "
            "so the share in any one presentation varies around 20%.",
            md_table(flagged),
        ],
    )
    if diff_sql.max() > 1e-9 or diff_udf.max() > 1e-9:
        raise RuntimeError("Warehouse scores differ from scikit-learn: see reports/scoring.md")
    return parity


# ---------------------------------------------------------------------
# Governance
# ---------------------------------------------------------------------
def govern(conn, s: Settings) -> None:
    for name, sql in sqlrunner.read("govern", s.template_vars()):
        sf.run(conn, sql, name)


def _as_role(conn, s: Settings, role: str) -> None:
    sf.run(
        conn,
        f"USE ROLE {role};\nUSE SECONDARY ROLES NONE;\n"
        f"USE WAREHOUSE {s.warehouse};\nUSE DATABASE {s.database};",
        f"as {role}",
    )


def _try(conn, sql: str):
    try:
        return sf.query(conn, sql), None
    except Exception as err:
        return None, str(err).splitlines()[0]


def verify_governance(conn, s: Settings, paths: Paths) -> pd.DataFrame:
    """Query as each role and check what it can and cannot see."""
    checks = []

    def record(role, check, expected, actual, passed):
        checks.append(
            {
                "role": role,
                "check": check,
                "expected": expected,
                "actual": actual,
                "pass": bool(passed),
            }
        )

    outcomes = "SELECT gender, has_disability FROM analytics.student_outcomes"
    _as_role(conn, s, s.engineer_role)
    df, _ = _try(conn, f"SELECT count(DISTINCT gender) AS n FROM ({outcomes})")
    record(
        s.engineer_role,
        "sees gender unmasked",
        "2 values",
        f"{int(df['n'][0])} values",
        int(df["n"][0]) == 2,
    )
    df, _ = _try(conn, "SELECT count(DISTINCT code_module) AS n FROM support.risk_scores")
    record(
        s.engineer_role,
        "sees risk scores for all modules",
        "7 modules",
        f"{int(df['n'][0])} modules",
        int(df["n"][0]) == 7,
    )

    _as_role(conn, s, s.analyst_role)
    df, _ = _try(conn, f"SELECT DISTINCT gender, has_disability FROM ({outcomes})")
    shown = ", ".join(f"{g}/{d}" for g, d in df.itertuples(index=False))
    masked = set(df["gender"]) == {"***"} and df["has_disability"].isna().all()
    record(s.analyst_role, "sees gender and disability masked", "***/None", shown, masked)
    df, _ = _try(conn, "SELECT count(*) AS n FROM analytics.equity_outcomes")
    record(
        s.analyst_role,
        "reads aggregated equity view",
        "rows > 0",
        f"{int(df['n'][0])} rows",
        int(df["n"][0]) > 0,
    )
    _, err = _try(conn, "SELECT count(*) AS n FROM mart.student_outcomes")
    record(
        s.analyst_role,
        "cannot read the base table",
        "access denied",
        "denied" if err else "allowed",
        err is not None,
    )

    _as_role(conn, s, s.support_role)
    df, _ = _try(conn, "SELECT DISTINCT code_module FROM support.risk_scores ORDER BY 1")
    seen = sorted(df["code_module"]) if df is not None else []
    record(
        s.support_role,
        "sees only assigned modules",
        ", ".join(s.support_modules),
        ", ".join(seen),
        seen == sorted(s.support_modules),
    )
    _, err = _try(conn, "SELECT count(*) AS n FROM analytics.student_outcomes")
    record(
        s.support_role,
        "cannot read analyst views",
        "access denied",
        "denied" if err else "allowed",
        err is not None,
    )

    sf.run(conn, f"USE ROLE {s.engineer_role};\nUSE SECONDARY ROLES ALL;", "restore role")
    table = pd.DataFrame(checks)
    write_report(
        paths.reports / "governance.md",
        "Governance checks",
        [
            "Each check runs in a session with only that role active (`USE SECONDARY "
            "ROLES NONE`). Without that, Snowflake also applies the user's other granted "
            "roles, and a user who holds the engineer role would see unmasked data even "
            "when acting as an analyst.",
            md_table(table),
            f"**{int(table['pass'].sum())} of {len(table)} checks passed.**",
        ],
    )
    if not table["pass"].all():
        raise RuntimeError("Governance checks failed: see reports/governance.md")
    return table


# ---------------------------------------------------------------------
# Automation: stream, procedures and a task graph
# ---------------------------------------------------------------------
def _procedure(name: str, body: str, comment: str) -> str:
    return (
        f"CREATE OR REPLACE PROCEDURE ops.{name}()\nRETURNS VARCHAR\nLANGUAGE SQL\n"
        f"COMMENT = '{comment}'\nEXECUTE AS OWNER\nAS\n$$\nBEGIN\n{body}\n"
        f"RETURN '{name} done';\nEND;\n$$;"
    )


def automation_sql(s: Settings, paths: Paths) -> str:
    parts = dict(transform_sql(s))
    features = parts.pop("04_features.sql")
    refresh = "\n".join(parts.values())
    spec, meta = model_spec(paths)
    scoring = features + "\n" + scoring_sql(spec, meta)
    tag = "QUERY_TAG = 'sfp:task'"
    return "\n\n".join(
        [
            f"USE ROLE {s.engineer_role};",
            f"USE WAREHOUSE {s.warehouse};",
            f"USE DATABASE {s.database};",
            "USE SCHEMA ops;",
            "CREATE TABLE IF NOT EXISTS raw.student_vle_landing LIKE raw.student_vle;",
            "CREATE OR REPLACE STREAM ops.student_vle_landing_stream\n"
            "    ON TABLE raw.student_vle_landing APPEND_ONLY = TRUE\n"
            "    COMMENT = 'New activity rows not yet added to raw.student_vle';",
            _procedure("refresh_marts", refresh, "Rebuild staging, intermediate and mart tables"),
            _procedure("score_students", scoring, "Rebuild features and risk scores"),
            "ALTER TASK IF EXISTS ops.t_ingest SUSPEND;",
            f"CREATE OR REPLACE TASK ops.t_ingest\n    WAREHOUSE = {s.warehouse}\n"
            "    SCHEDULE = 'USING CRON 0 6 * * MON Pacific/Auckland'\n"
            f"    {tag}\n"
            "    COMMENT = 'Weekly: append new activity from the landing stream'\n"
            "    WHEN SYSTEM$STREAM_HAS_DATA('ops.student_vle_landing_stream')\nAS\n"
            "    INSERT INTO raw.student_vle\n"
            "    SELECT code_module, code_presentation, id_student, id_site, date, sum_click\n"
            "    FROM ops.student_vle_landing_stream;",
            f"CREATE OR REPLACE TASK ops.t_refresh\n    WAREHOUSE = {s.warehouse}\n    {tag}\n"
            "    AFTER ops.t_ingest\nAS\n    CALL ops.refresh_marts();",
            f"CREATE OR REPLACE TASK ops.t_score\n    WAREHOUSE = {s.warehouse}\n    {tag}\n"
            "    AFTER ops.t_refresh\nAS\n    CALL ops.score_students();",
        ]
    )


def _fingerprint(conn) -> dict:
    row = sf.query(
        conn,
        "SELECT (SELECT count(*) FROM raw.student_vle) AS raw_rows, "
        "(SELECT sum(total_clicks) FROM mart.student_outcomes) AS mart_clicks, "
        "(SELECT count(*) FROM scoring.risk_scores) AS scored, "
        "(SELECT round(sum(score), 6) FROM scoring.risk_scores) AS score_sum",
    ).iloc[0]
    return {
        "raw_rows": int(row["raw_rows"]),
        "mart_clicks": int(row["mart_clicks"]),
        "scored": int(row["scored"]),
        "score_sum": float(row["score_sum"]),
    }


def _wait_for_task(conn, task: str, since: str, timeout: int = 1200) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = sf.scalar(
            conn,
            "SELECT state FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY("
            f"TASK_NAME => '{task.upper()}', "
            f"SCHEDULED_TIME_RANGE_START => '{since}'::TIMESTAMP_LTZ)) "
            "ORDER BY scheduled_time DESC LIMIT 1",
        )
        if state in ("SUCCEEDED", "FAILED", "CANCELLED", "SKIPPED"):
            return state
        time.sleep(15)
    return "TIMED OUT"


def automate(conn, s: Settings, paths: Paths) -> pd.DataFrame:
    """Create the task graph, then show that an incremental run gives the same result."""
    sf.run(conn, automation_sql(s, paths), "automation objects")
    sf.use(conn, s)
    before = _fingerprint(conn)

    held_back = "code_presentation = '2014J' AND date >= 200"
    with sf.query_tag(conn, "automate"):
        sf.run(
            conn,
            "TRUNCATE TABLE raw.student_vle_landing;\n"
            "INSERT INTO raw.student_vle_landing\n"
            f"SELECT * FROM raw.student_vle WHERE {held_back};\n"
            f"DELETE FROM raw.student_vle WHERE {held_back};\n"
            "CALL ops.refresh_marts();\nCALL ops.score_students();",
            "hold back the latest weeks",
        )
        middle = _fingerprint(conn)
        start = sf.scalar(conn, "SELECT to_varchar(current_timestamp())")
        sf.run(
            conn,
            "ALTER TASK ops.t_score RESUME;\nALTER TASK ops.t_refresh RESUME;\n"
            "EXECUTE TASK ops.t_ingest;",
            "run the task graph",
        )
        states = {t: _wait_for_task(conn, t, start) for t in ("t_ingest", "t_refresh", "t_score")}
        sf.run(
            conn, "ALTER TASK ops.t_refresh SUSPEND;\nALTER TASK ops.t_score SUSPEND;", "suspend"
        )
        after = _fingerprint(conn)
        stream_empty = not sf.scalar(
            conn, "SELECT SYSTEM$STREAM_HAS_DATA('ops.student_vle_landing_stream')"
        )

    table = pd.DataFrame(
        [
            {"state": "full load", **before},
            {"state": "latest weeks held back", **middle},
            {"state": "after the task graph ran", **after},
        ]
    )
    same = all(np.isclose(float(before[k]), float(after[k])) for k in before)
    passed = same and stream_empty and all(v == "SUCCEEDED" for v in states.values())
    write_report(
        paths.reports / "automation.md",
        "Incremental refresh with a stream and a task graph",
        [
            "Task graph: `t_ingest` (weekly, only when the stream has new rows) appends new "
            "activity, then `t_refresh` rebuilds the marts and `t_score` rebuilds the risk scores.",
            "Test: the activity rows of the 2014J presentations from day 200 on "
            "were moved to a landing table, as if they had just arrived. The task graph was "
            "then run once. The result must equal the full load.",
            md_table(table),
            md_table(pd.DataFrame([{"task": k, "state": v} for k, v in states.items()])),
            f"Stream empty after the run: {stream_empty}. Same totals as the full load: {same}.",
            f"**{'Passed' if passed else 'Failed'}.** The tasks were suspended again afterwards, "
            "so nothing runs on a schedule and no credits are used.",
        ],
    )
    if not passed:
        raise RuntimeError(
            "Incremental refresh did not reproduce the full load: see reports/automation.md"
        )
    return table


# ---------------------------------------------------------------------
# Operations: zero-copy clone and Time Travel
# ---------------------------------------------------------------------
def ops_demo(conn, s: Settings, paths: Paths) -> pd.DataFrame:
    dev = "mart_dev"
    steps = []

    def step(action, sql, fetch=None):
        t0 = time.perf_counter()
        cur = conn.cursor()
        cur.execute(sql)
        value = cur.fetchone()[0] if fetch else ""
        steps.append(
            {
                "step": action,
                "seconds": round(time.perf_counter() - t0, 2),
                "result": value,
                "query_id": cur.sfqid,
            }
        )
        return cur.sfqid, value

    sf.use(conn, s)
    with sf.query_tag(conn, "ops"):
        step("clone the mart schema (zero-copy)", f"CREATE OR REPLACE SCHEMA {dev} CLONE mart")
        step("rows in the clone", f"SELECT count(*) FROM {dev}.student_outcomes", True)
        qid, _ = step(
            "mistake: delete module AAA in the clone",
            f"DELETE FROM {dev}.student_outcomes WHERE code_module = 'AAA'",
        )
        step("rows after the mistake", f"SELECT count(*) FROM {dev}.student_outcomes", True)
        step(
            "Time Travel: copy the table as it was before the delete",
            f"CREATE OR REPLACE TABLE {dev}.student_outcomes_restored CLONE "
            f"{dev}.student_outcomes BEFORE (STATEMENT => '{qid}')",
        )
        step(
            "swap the restored copy into place",
            f"ALTER TABLE {dev}.student_outcomes SWAP WITH {dev}.student_outcomes_restored",
        )
        step("drop the damaged copy", f"DROP TABLE {dev}.student_outcomes_restored")
        step("rows after the restore", f"SELECT count(*) FROM {dev}.student_outcomes", True)
        step("mistake: drop a table", f"DROP TABLE {dev}.presentation_summary")
        step("UNDROP the table", f"UNDROP TABLE {dev}.presentation_summary")
        step(
            "rows in the undropped table", f"SELECT count(*) FROM {dev}.presentation_summary", True
        )
        step("remove the clone", f"DROP SCHEMA {dev}")

    table = pd.DataFrame(steps).drop(columns="query_id")
    write_report(
        paths.reports / "operations.md",
        "Zero-copy clone and Time Travel",
        [
            "A full copy of the mart schema was made for testing without copying any data: "
            "a clone shares storage with its source until either one changes. Mistakes in the "
            "clone were then undone with Time Travel and UNDROP.",
            md_table(table),
        ],
    )
    return table


# ---------------------------------------------------------------------
# Cost
# ---------------------------------------------------------------------
def cost(conn, s: Settings, paths: Paths) -> pd.DataFrame:
    sf.use(conn, s)
    credits = sf.query(
        conn,
        "SELECT coalesce(sum(credits_used), 0) AS credits, "
        "coalesce(sum(credits_used_compute), 0) AS compute, "
        "coalesce(sum(credits_used_cloud_services), 0) AS cloud_services "
        # ACCOUNT_USAGE is the complete record. The INFORMATION_SCHEMA function of the
        # same name can omit a warehouse's usage entirely, so it is not used here.
        "FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY "
        "WHERE start_time >= DATEADD('day', -14, CURRENT_DATE()) "
        f"AND warehouse_name = '{s.warehouse}'",
    ).iloc[0]
    by_step = sf.query(
        conn,
        "SELECT coalesce(nullif(query_tag, ''), 'untagged') AS step, count(*) AS queries, "
        "round(sum(execution_time) / 1000, 1) AS execution_seconds, "
        "round(sum(bytes_scanned) / power(1024, 3), 3) AS gb_scanned, "
        "sum(rows_produced) AS rows_produced "
        "FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY_BY_WAREHOUSE("
        f"WAREHOUSE_NAME => '{s.warehouse}', RESULT_LIMIT => 10000)) "
        "WHERE query_tag LIKE 'sfp:%' "
        "GROUP BY 1 ORDER BY execution_seconds DESC",
    )
    for col in by_step.columns.drop("step"):
        by_step[col] = pd.to_numeric(by_step[col], errors="coerce").astype(float)  # Decimals
    total = float(by_step["execution_seconds"].sum()) or 1.0
    by_step["share_of_time"] = (by_step["execution_seconds"] / total).round(3)
    by_step["credits_estimate"] = (by_step["share_of_time"] * float(credits["credits"])).round(4)
    for col in ("queries", "rows_produced"):
        by_step[col] = by_step[col].fillna(0).astype(int)
    summary = pd.DataFrame(
        [
            {
                "measure": "warehouse credits, last 14 days",
                "value": round(float(credits["credits"]), 4),
            },
            {"measure": "of which compute", "value": round(float(credits["compute"]), 4)},
            {
                "measure": "of which cloud services",
                "value": round(float(credits["cloud_services"]), 4),
            },
            {
                "measure": f"cost at USD {s.usd_per_credit:.2f} per credit",
                "value": round(float(credits["credits"]) * s.usd_per_credit, 2),
            },
        ]
    )
    write_report(
        paths.reports / "cost.md",
        "Cost of running the platform",
        [
            f"Warehouse `{s.warehouse}` (X-Small, suspends after 60 idle seconds), with a "
            f"resource monitor that suspends it at {s.credit_quota} credits a month.",
            md_table(summary),
            "## By step",
            "Every query carries a tag naming the step that ran it. Credits are billed per "
            "warehouse, not per query, so credits by step are estimated from each step's share "
            "of execution time.",
            md_table(by_step),
            "Credits come from `SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY`, which "
            "can lag by up to three hours, so run this step again later for final numbers.",
        ],
    )
    return by_step


# ---------------------------------------------------------------------
# Teardown
# ---------------------------------------------------------------------
def teardown(conn, s: Settings) -> None:
    sf.run(
        conn,
        f"USE ROLE {s.admin_role};\n"
        f"ALTER TASK IF EXISTS {s.database}.ops.t_ingest SUSPEND;\n"
        f"DROP DATABASE IF EXISTS {s.database};\n"
        f"DROP WAREHOUSE IF EXISTS {s.warehouse};\n"
        f"DROP RESOURCE MONITOR IF EXISTS {s.monitor};\n"
        + "".join(
            f"DROP ROLE IF EXISTS {r};\n"
            for r in (s.support_role, s.analyst_role, s.governor_role, s.engineer_role)
        ),
        "teardown",
    )


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
