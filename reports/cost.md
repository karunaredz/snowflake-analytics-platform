# Cost of running the platform

*Written by `sfp` on 2026-12-22 23:13 UTC.*

Warehouse `LA_WH` (X-Small, suspends after 60 idle seconds), with a resource monitor that suspends it at 10 credits a month.

| measure | value |
| --- | --- |
| warehouse credits, last 14 days | 0.4193 |
| of which compute | 0.4047 |
| of which cloud services | 0.0145 |
| cost at USD 3.00 per credit | 1.26 |

## By step

Every query carries a tag naming the step that ran it. Credits are billed per warehouse, not per query, so credits by step are estimated from each step's share of execution time.

| step | queries | execution_seconds | gb_scanned | rows_produced | share_of_time | credits_estimate |
| --- | --- | --- | --- | --- | --- | --- |
| sfp:automate | 123 | 66.6 | 1.872 | 37896690 | 0.37 | 0.1551 |
| sfp:task | 72 | 66.1 | 1.384 | 30042186 | 0.367 | 0.1539 |
| sfp:load | 44 | 16.1 | 0.079 | 21801940 | 0.089 | 0.0373 |
| sfp:build | 40 | 15.7 | 0.915 | 18805788 | 0.087 | 0.0365 |
| sfp:ops | 19 | 8.5 | 0.002 | 63690 | 0.047 | 0.0197 |
| sfp:score | 10 | 5.8 | 0.004 | 110140 | 0.032 | 0.0134 |
| sfp:reconcile | 14 | 1.1 | 0.005 | 181820 | 0.006 | 0.0025 |

Credits come from `SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY`, which can lag by up to three hours, so run this step again later for final numbers.
