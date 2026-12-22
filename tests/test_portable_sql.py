"""The portable SQL must give exactly the tables that the original pipeline gives."""

from __future__ import annotations

import duckdb
import pytest

from sfplatform import sqlrunner
from sfplatform.config import RECONCILED_TABLES, Settings
from sfplatform.reconcile import compare

from .conftest import FIXTURES


@pytest.fixture
def portable(raw_con):
    for _, sql in sqlrunner.read("transform", Settings().template_vars()):
        raw_con.execute(sql)
    return raw_con


@pytest.fixture
def original():
    from learning_analytics.load import load_raw
    from learning_analytics.transform import build_models

    con = duckdb.connect(":memory:")
    load_raw(con, FIXTURES)
    build_models(con)
    yield con
    con.close()


@pytest.mark.parametrize("table", [t for t in RECONCILED_TABLES if t.startswith("mart.")])
def test_marts_match_the_original_pipeline(portable, original, table):
    keys = RECONCILED_TABLES[table]
    result = compare(
        portable.execute(f"SELECT * FROM {table}").df(),
        original.execute(f"SELECT * FROM {table}").df(),
        keys,
    )
    assert result["rows_a"] == result["rows_b"] > 0
    assert result["only_a"] == result["only_b"] == 0
    assert result["cells_different"] == 0, result


def test_features_exist_for_enrolled_students(portable):
    df = portable.execute("SELECT * FROM scoring.features").df()
    assert len(df) > 0
    assert df["clicks_to_date"].ge(0).all()
    assert set(df["has_disability"]) <= {"Yes", "No"}


def test_no_duckdb_only_syntax_is_left():
    for name, sql in sqlrunner.read("transform", Settings().template_vars()):
        upper = sql.upper()
        for bad in ("FILTER (", "GROUP BY ALL", "ORDER BY ALL", "ARG_MIN", "::INT"):
            if bad == "::INT":
                continue  # supported by both
            assert bad not in upper, f"{name} uses {bad}"


def test_tie_in_first_score_is_broken_by_assessment_id(raw_con):
    raw_con.execute(
        """INSERT INTO raw.assessments VALUES ('AAA', '2013J', '90', 'CMA', '19', '0');
           INSERT INTO raw.student_assessment VALUES ('90', '101', '18', '0', '10')"""
    )
    for _, sql in sqlrunner.read("transform", Settings().template_vars()):
        raw_con.execute(sql)
    first = raw_con.execute(
        "SELECT first_coursework_score FROM intermediate.student_assessment_summary "
        "WHERE code_module = 'AAA' AND id_student = 101"
    ).fetchone()[0]
    assert first == 80  # assessment 1 (id 1) wins the tie on day 19 over id 90
