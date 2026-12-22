"""The comparison used for reconciliation finds what it should, and only that."""

from __future__ import annotations

from decimal import Decimal

import numpy as np
import pandas as pd

from sfplatform.reconcile import compare


def frame():
    return pd.DataFrame(
        {
            "id": [1, 2, 3],
            "name": ["a", "b", None],
            "value": [1.0, 2.5, np.nan],
            "flag": [True, False, True],
        }
    )


def test_identical_frames():
    out = compare(frame(), frame().sample(frac=1, random_state=0), ["id"])
    assert out["cells_different"] == 0 and out["only_a"] == out["only_b"] == 0


def test_upper_case_columns_and_decimals_from_snowflake():
    snow = frame().rename(columns=str.upper)
    snow["VALUE"] = [Decimal("1.0"), Decimal("2.5"), None]
    assert compare(snow, frame(), ["id"])["cells_different"] == 0


def test_finds_a_changed_cell_and_a_missing_row():
    other = frame()
    other.loc[1, "value"] = 2.6
    other = other.iloc[:2]
    out = compare(frame(), other, ["id"])
    assert out["only_a"] == 1
    assert out["cells_different"] == 1
    assert out["worst_column"] == "value"
    assert abs(out["max_difference"] - 0.1) < 1e-9


def test_tiny_float_noise_is_tolerated():
    other = frame()
    other["value"] = other["value"] * (1 + 1e-12)
    assert compare(frame(), other, ["id"])["cells_different"] == 0


def test_different_columns_are_reported():
    out = compare(frame(), frame().drop(columns="flag"), ["id"])
    assert out["cells_different"] == -1


def test_booleans_match_zero_one_columns():
    other = frame()
    other["flag"] = other["flag"].astype(int)
    assert compare(frame(), other, ["id"])["cells_different"] == 0
