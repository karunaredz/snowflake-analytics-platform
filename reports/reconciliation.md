# Reconciliation: Snowflake against DuckDB

*Written by `sfp` on 2026-12-22 10:51 UTC.*

The same SQL files were run on Snowflake (in the cloud) and on DuckDB (on this machine), over the same source files. Every row was matched on its key and every cell compared: text exactly, numbers within a relative tolerance of 1e-9.

| table | rows_snowflake | rows_duckdb | columns | only_in_snowflake | only_in_duckdb | cells_compared | cells_different | worst_column | max_difference | identical |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mart.student_outcomes | 32593 | 32593 | 29 | 0 | 0 | 945197 | 0 |  | 0.0 | True |
| mart.presentation_summary | 22 | 22 | 9 | 0 | 0 | 198 | 0 |  | 0.0 | True |
| mart.weekly_engagement | 3202 | 3202 | 2 | 0 | 0 | 6404 | 0 |  | 0.0 | True |
| mart.equity_outcomes | 23 | 23 | 4 | 0 | 0 | 92 | 0 |  | 0.0 | True |
| scoring.features | 27535 | 27535 | 21 | 0 | 0 | 578235 | 0 |  | 0.0 | True |
| scoring.risk_scores | 27535 | 27535 | 4 | 0 | 0 | 110140 | 0 |  | 0.0 | True |

**6 of 6 tables identical; 1,640,266 cells compared.**
