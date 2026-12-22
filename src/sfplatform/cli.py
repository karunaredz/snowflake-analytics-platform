"""Command line: `sfp <step>`.

sfp setup              roles, warehouse, resource monitor, database (ACCOUNTADMIN)
sfp load               upload the OULAD files and COPY them into raw tables
sfp build              staging, intermediate, mart and feature tables
sfp score              risk scores in SQL and a Python UDF, checked against scikit-learn
sfp govern             secure views, tags, masking and row access policies
sfp verify-governance  query as each role and check what it can see
sfp reconcile          compare every table with a DuckDB build of the same SQL
sfp automate           stream and task graph; test an incremental refresh
sfp ops                zero-copy clone and Time Travel
sfp cost               credits and time by step
sfp all                every step above, in order
sfp teardown --yes     remove everything the platform created
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import sf, steps
from .config import Paths, Settings
from .reconcile import reconcile

log = logging.getLogger("sfp")

ORDER = [
    "setup",
    "load",
    "build",
    "score",
    "govern",
    "verify-governance",
    "reconcile",
    "automate",
    "ops",
    "cost",
]


def run_step(name: str, conn, s: Settings, paths: Paths) -> None:
    log.info("=== %s ===", name)
    if name == "setup":
        steps.setup(conn, s)
    elif name == "load":
        steps.load(conn, s, paths)
    elif name == "build":
        steps.build(conn, s)
    elif name == "score":
        steps.score(conn, s, paths)
    elif name == "govern":
        steps.govern(conn, s)
    elif name == "verify-governance":
        steps.verify_governance(conn, s, paths)
    elif name == "reconcile":
        spec, meta = steps.model_spec(paths)
        reconcile(conn, s, paths, steps.scoring_sql(spec, meta))
    elif name == "automate":
        steps.automate(conn, s, paths)
    elif name == "ops":
        steps.ops_demo(conn, s, paths)
    elif name == "cost":
        steps.cost(conn, s, paths)
    else:
        raise ValueError(name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sfp", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=[*ORDER, "all", "teardown"])
    parser.add_argument("--yes", action="store_true", help="confirm teardown")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("snowflake").setLevel(logging.WARNING)

    s, paths = Settings(), Paths(Path.cwd())
    conn = sf.connect(s)
    try:
        if args.step == "teardown":
            if not args.yes:
                print(
                    "This drops the database, warehouse, resource monitor and roles. "
                    "Run `sfp teardown --yes` to confirm."
                )
                return 1
            steps.teardown(conn, s)
            return 0
        for name in ORDER if args.step == "all" else [args.step]:
            run_step(name, conn, s, paths)
    except Exception as err:
        log.error("%s", err)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
