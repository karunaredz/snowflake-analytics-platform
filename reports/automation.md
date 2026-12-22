# Incremental refresh with a stream and a task graph

*Written by `sfp` on 2026-12-22 11:04 UTC.*

Task graph: `t_ingest` (weekly, only when the stream has new rows) appends new activity, then `t_refresh` rebuilds the marts and `t_score` rebuilds the risk scores.

Test: the activity rows of the 2014J presentations from day 200 on were moved to a landing table, as if they had just arrived. The task graph was then run once. The result must equal the full load.

| state | raw_rows | mart_clicks | scored | score_sum |
| --- | --- | --- | --- | --- |
| full load | 10655280 | 39605099 | 27535 | 12157.069116 |
| latest weeks held back | 10071649 | 37154305 | 27535 | 12157.069116 |
| after the task graph ran | 10655280 | 39605099 | 27535 | 12157.069116 |

| task | state |
| --- | --- |
| t_ingest | SUCCEEDED |
| t_refresh | SUCCEEDED |
| t_score | SUCCEEDED |

Stream empty after the run: True. Same totals as the full load: True.

**Passed.** The tasks were suspended again afterwards, so nothing runs on a schedule and no credits are used.
