"""Compile the early-warning model into SQL, so it runs inside the warehouse.

The model from the student-retention-model repository is a scikit-learn
pipeline: median imputation with missing-value indicators, standard scaling,
one-hot encoding, then logistic regression. Every step is a fixed formula, so
the whole pipeline can be written as one SQL expression:

    logit = b0 + sum_j w_j * (coalesce(x_j, median_j) - mean_j) / scale_j
               + sum_j w_j' * ((x_j IS NULL) - mean_j') / scale_j'
               + sum_k w_k * (category = level_k)
    score = 1 / (1 + exp(-logit))

Scoring in SQL means no Python runtime, no package versions to match, and no
data leaving the warehouse. The same model is also written as a Python UDF,
and both are checked against scikit-learn's own predictions.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class LinearSpec:
    """Everything needed to score the model, as plain numbers."""

    intercept: float
    numeric: list[dict] = field(default_factory=list)  # name, median, mean, scale, weight
    indicators: list[dict] = field(default_factory=list)  # name, mean, scale, weight
    categorical: list[dict] = field(default_factory=list)  # name, level, weight
    calibration: dict = field(default_factory=lambda: {"method": "none"})

    def to_json(self) -> str:
        return json.dumps(self.__dict__, indent=2)

    @classmethod
    def from_json(cls, text: str) -> LinearSpec:
        return cls(**json.loads(text))


def extract_spec(pipeline, calibrator=None) -> LinearSpec:
    """Read the fitted numbers out of the scikit-learn pipeline."""
    prep, model = pipeline.named_steps["prep"], pipeline.named_steps["model"]
    if not hasattr(model, "coef_"):
        raise TypeError(
            f"Only linear models can be compiled to SQL, not {type(model).__name__}. "
            "Use a Python UDF or Snowpark ML for tree models."
        )
    coef = model.coef_.ravel()
    names = list(prep.get_feature_names_out())
    weights = dict(zip(names, coef, strict=True))

    num_name, num_pipe, num_cols = next(t for t in prep.transformers_ if t[0] == "num")
    imputer, scaler = num_pipe.named_steps["simpleimputer"], num_pipe.named_steps["standardscaler"]
    with_indicator = (
        [num_cols[i] for i in imputer.indicator_.features_] if imputer.add_indicator else []
    )
    scaled_cols = list(num_cols) + [f"missingindicator_{c}" for c in with_indicator]

    spec = LinearSpec(intercept=float(model.intercept_[0]))
    for i, col in enumerate(scaled_cols):
        entry = {
            "mean": float(scaler.mean_[i]),
            "scale": float(scaler.scale_[i]),
            "weight": float(weights[f"{num_name}__{col}"]),
        }
        if i < len(num_cols):
            spec.numeric.append({"name": col, "median": float(imputer.statistics_[i]), **entry})
        else:
            spec.indicators.append({"name": col.removeprefix("missingindicator_"), **entry})

    cat_name, encoder, cat_cols = next(t for t in prep.transformers_ if t[0] == "cat")
    for col, levels in zip(cat_cols, encoder.categories_, strict=True):
        for level in levels:
            spec.categorical.append(
                {
                    "name": col,
                    "level": str(level),
                    "weight": float(weights[f"{cat_name}__{col}_{level}"]),
                }
            )

    if calibrator is not None and getattr(calibrator, "method", "none") != "none":
        spec.calibration = _calibration_spec(calibrator)
    return spec


def _calibration_spec(calibrator) -> dict:
    model = calibrator._model
    if calibrator.method == "platt":
        return {
            "method": "platt",
            "a": float(model.coef_.ravel()[0]),
            "b": float(model.intercept_[0]),
        }
    if calibrator.method == "isotonic":
        return {
            "method": "isotonic",
            "x": [float(v) for v in model.X_thresholds_],
            "y": [float(v) for v in model.y_thresholds_],
        }
    raise ValueError(f"Unknown calibration method {calibrator.method!r}")


# ---------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------
def _num(value: float) -> str:
    return repr(float(value))


def _quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def logit_sql(spec: LinearSpec, alias: str = "f") -> str:
    terms = [_num(spec.intercept)]
    for t in spec.numeric:
        x = f"coalesce({alias}.{t['name']}, {_num(t['median'])})"
        terms.append(f"{_num(t['weight'])} * ({x} - {_num(t['mean'])}) / {_num(t['scale'])}")
    for t in spec.indicators:
        x = f"(CASE WHEN {alias}.{t['name']} IS NULL THEN 1.0 ELSE 0.0 END)"
        terms.append(f"{_num(t['weight'])} * ({x} - {_num(t['mean'])}) / {_num(t['scale'])}")
    for t in spec.categorical:
        terms.append(
            f"{_num(t['weight'])} * (CASE WHEN {alias}.{t['name']} = {_quote(t['level'])} "
            "THEN 1.0 ELSE 0.0 END)"
        )
    return "\n    + ".join(terms)


def score_sql(spec: LinearSpec, alias: str = "f") -> str:
    """The model score (probability before calibration)."""
    return f"1.0 / (1.0 + exp(-(\n    {logit_sql(spec, alias)}\n)))"


def risk_sql(spec: LinearSpec, score: str) -> str:
    """Calibrated probability, from the score expression or column `score`."""
    cal = spec.calibration
    if cal["method"] == "none":
        return score
    if cal["method"] == "platt":
        clipped = f"least(greatest({score}, 1e-6), 1 - 1e-6)"
        z = f"{_num(cal['a'])} * ln({clipped} / (1 - {clipped})) + {_num(cal['b'])}"
        return f"1.0 / (1.0 + exp(-({z})))"
    xs, ys = cal["x"], cal["y"]
    parts = [f"WHEN {score} <= {_num(xs[0])} THEN {_num(ys[0])}"]
    for x0, x1, y0, y1 in zip(xs[:-1], xs[1:], ys[:-1], ys[1:], strict=True):
        if x1 == x0:
            continue
        slope = (y1 - y0) / (x1 - x0)
        parts.append(
            f"WHEN {score} <= {_num(x1)} THEN {_num(y0)} + {_num(slope)} * ({score} - {_num(x0)})"
        )
    parts.append(f"ELSE {_num(ys[-1])}")
    return "CASE " + " ".join(parts) + " END"


# ---------------------------------------------------------------------
# Python (for the UDF, and for checking the SQL)
# ---------------------------------------------------------------------
def python_source(spec: LinearSpec, function_name: str = "score") -> str:
    """A dependency-free Python function with the same arithmetic."""
    args = [t["name"] for t in spec.numeric] + sorted({t["name"] for t in spec.categorical})
    lines = [
        f"def {function_name}({', '.join(args)}):",
        "    import math",
        f"    z = {spec.intercept!r}",
    ]
    for t in spec.numeric:
        name = t["name"]
        lines.append(
            f"    z += {t['weight']!r} * (({name} if {name} is not None else {t['median']!r})"
            f" - {t['mean']!r}) / {t['scale']!r}"
        )
    for t in spec.indicators:
        name = t["name"]
        lines.append(
            f"    z += {t['weight']!r} * ((1.0 if {name} is None else 0.0) - {t['mean']!r})"
            f" / {t['scale']!r}"
        )
    for t in spec.categorical:
        lines.append(f"    z += {t['weight']!r} if {t['name']} == {t['level']!r} else 0.0")
    lines.append("    return 1.0 / (1.0 + math.exp(-z))")
    return "\n".join(lines) + "\n"


def udf_arguments(spec: LinearSpec) -> list[tuple[str, str]]:
    numeric = [(t["name"], "FLOAT") for t in spec.numeric]
    categorical = [(name, "VARCHAR") for name in sorted({t["name"] for t in spec.categorical})]
    return numeric + categorical


def udf_sql(spec: LinearSpec, name: str = "scoring.risk_score_udf") -> str:
    """CREATE FUNCTION statement for a Python UDF that needs no packages."""
    args = ", ".join(f"{a} {t}" for a, t in udf_arguments(spec))
    return (
        f"CREATE OR REPLACE FUNCTION {name}({args})\n"
        "RETURNS FLOAT\nLANGUAGE PYTHON\nRUNTIME_VERSION = '3.11'\nHANDLER = 'score'\n"
        f"AS $$\n{python_source(spec)}$$;"
    )


def predict_python(spec: LinearSpec, rows: list[dict]) -> np.ndarray:
    namespace: dict = {}
    exec(python_source(spec), namespace)  # noqa: S102 - code generated above from numbers only
    fn = namespace["score"]
    names = [a for a, _ in udf_arguments(spec)]
    out = []
    for row in rows:
        values = [None if _is_missing(row.get(n)) else row.get(n) for n in names]
        out.append(fn(*values))
    return np.asarray(out)


def _is_missing(value) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def load_model(model_dir: Path):
    """The pipeline, the calibrator (if any) and the metadata from student-retention-model."""
    import joblib

    model = joblib.load(model_dir / "model.joblib")
    meta = json.loads((model_dir / "metadata.json").read_text(encoding="utf-8"))
    calibrator = None
    if meta.get("calibration_method", "none") != "none":
        # The calibrator is a class from the student-retention-model package,
        # which must be installed to read it.
        try:
            calibrator = joblib.load(model_dir / "calibrator.joblib")
        except ModuleNotFoundError as err:
            raise RuntimeError(
                "This model has a calibrator; install student-retention-model to read it"
            ) from err
    return model, calibrator, meta
