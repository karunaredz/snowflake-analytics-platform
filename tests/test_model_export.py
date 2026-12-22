"""The compiled model must reproduce scikit-learn's predictions exactly."""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from sfplatform.model_export import (
    LinearSpec,
    extract_spec,
    predict_python,
    risk_sql,
    score_sql,
)

NUMERIC = ["clicks", "score", "days"]
CATEGORICAL = ["module", "education"]


def data(n=500, seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(
        {
            "clicks": rng.poisson(20, n).astype(float),
            "score": rng.uniform(0, 100, n),
            "days": rng.integers(0, 28, n).astype(float),
            "module": rng.choice(["AAA", "BBB", "CCC"], n),
            "education": rng.choice(["A Level", "HE", "Lower"], n),
        }
    )
    df.loc[rng.random(n) < 0.2, "score"] = np.nan
    df.loc[rng.random(n) < 0.1, "days"] = np.nan
    df["y"] = (rng.random(n) < 1 / (1 + np.exp(0.05 * df["clicks"] - 1))).astype(int)
    return df


def pipeline() -> Pipeline:
    prep = ColumnTransformer(
        [
            (
                "num",
                make_pipeline(
                    SimpleImputer(strategy="median", add_indicator=True), StandardScaler()
                ),
                NUMERIC,
            ),
            ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
        ],
        sparse_threshold=0,
    )
    return Pipeline([("prep", prep), ("model", LogisticRegression(alpha=1.0, max_iter=2000))])


@pytest.fixture
def fitted():
    df = data()
    model = pipeline().fit(df[NUMERIC + CATEGORICAL], df["y"])
    return model, df


def sql_scores(spec: LinearSpec, df: pd.DataFrame, risk: bool = False) -> np.ndarray:
    con = duckdb.connect(":memory:")
    con.register("f", df)
    expr = score_sql(spec, "f")
    if risk:
        expr = risk_sql(spec, f"({expr})")
    return con.execute(f"SELECT {expr} AS s FROM f").df()["s"].to_numpy()


def test_sql_matches_scikit_learn(fitted):
    model, df = fitted
    spec = extract_spec(model)
    expected = model.predict_proba(df[NUMERIC + CATEGORICAL])[:, 1]
    assert np.max(np.abs(sql_scores(spec, df) - expected)) < 1e-12


def test_python_udf_source_matches_scikit_learn(fitted):
    model, df = fitted
    spec = extract_spec(model)
    expected = model.predict_proba(df[NUMERIC + CATEGORICAL])[:, 1]
    got = predict_python(spec, df.to_dict("records"))
    assert np.max(np.abs(got - expected)) < 1e-12


def test_unknown_category_scores_like_scikit_learn(fitted):
    model, df = fitted
    spec = extract_spec(model)
    new = df.head(5).assign(module="ZZZ")
    expected = model.predict_proba(new[NUMERIC + CATEGORICAL])[:, 1]
    assert np.max(np.abs(sql_scores(spec, new) - expected)) < 1e-12


def test_spec_round_trips_through_json(fitted):
    spec = extract_spec(fitted[0])
    again = LinearSpec.from_json(spec.to_json())
    assert again == spec
    assert {t["name"] for t in spec.indicators} == {"score", "days"}


def test_tree_models_are_refused():
    from sklearn.ensemble import HistGradientBoostingClassifier

    df = data()
    model = pipeline().set_params(model=HistGradientBoostingClassifier(max_iter=5))
    model.fit(df[NUMERIC + CATEGORICAL], df["y"])
    with pytest.raises(TypeError):
        extract_spec(model)


class _Cal:
    def __init__(self, method, model):
        self.method, self._model = method, model


def test_platt_and_isotonic_calibration_in_sql(fitted):
    model, df = fitted
    raw = model.predict_proba(df[NUMERIC + CATEGORICAL])[:, 1]
    y = df["y"].to_numpy()
    logit = np.log(raw / (1 - raw)).reshape(-1, 1)
    platt = LogisticRegression(alpha=0.0).fit(logit, y)
    spec = extract_spec(model, _Cal("platt", platt))
    expected = platt.predict_proba(logit)[:, 1]
    assert np.max(np.abs(sql_scores(spec, df, risk=True) - expected)) < 1e-9

    iso = IsotonicRegression(out_of_bounds="clip").fit(raw, y)
    spec = extract_spec(model, _Cal("isotonic", iso))
    assert np.max(np.abs(sql_scores(spec, df, risk=True) - iso.predict(raw))) < 1e-9
