# Scoring in the warehouse

*Written by `sfp` on 2026-12-22 10:51 UTC.*

Model: logistic_regression, trained 2026-12-21 23:24 UTC, compiled from the fitted scikit-learn pipeline (`model_spec.json`). Scores were computed in Snowflake two ways and compared with scikit-learn's own predictions on the same features, pulled out of Snowflake.

## Agreement with scikit-learn

| implementation | students | max_abs_difference | mean_abs_difference |
| --- | --- | --- | --- |
| SQL expression | 27535 | 2.22e-16 | 2.50e-17 |
| Python UDF | 27535 | 2.78e-16 | 2.57e-17 |

Differences of the order of 1e-16 are floating-point rounding: the three implementations compute the same model.

## Share of students flagged, by presentation

The thresholds were set to flag the top 20% of each module across all cohorts, so the share in any one presentation varies around 20%.

| code_presentation | flagged |
| --- | --- |
| 2013B | 0.186 |
| 2013J | 0.172 |
| 2014B | 0.205 |
| 2014J | 0.175 |
