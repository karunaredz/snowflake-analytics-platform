"""Fixtures: the hand-made sample of the dataset, loaded into DuckDB two ways."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def raw_con():
    """A DuckDB database holding the raw tables of the sample."""
    from learning_analytics.load import load_raw

    con = duckdb.connect(":memory:")
    load_raw(con, FIXTURES)
    yield con
    con.close()
