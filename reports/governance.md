# Governance checks

*Written by `sfp` on 2026-12-22 10:44 UTC.*

Each check runs in a session with only that role active (`USE SECONDARY ROLES NONE`). Without that, Snowflake also applies the user's other granted roles, and a user who holds the engineer role would see unmasked data even when acting as an analyst.

| role | check | expected | actual | pass |
| --- | --- | --- | --- | --- |
| LA_ENGINEER | sees gender unmasked | 2 values | 2 values | True |
| LA_ENGINEER | sees risk scores for all modules | 7 modules | 7 modules | True |
| LA_ANALYST | sees gender and disability masked | ***/None | ***/None | True |
| LA_ANALYST | reads aggregated equity view | rows > 0 | 23 rows | True |
| LA_ANALYST | cannot read the base table | access denied | denied | True |
| LA_SUPPORT | sees only assigned modules | AAA, BBB | AAA, BBB | True |
| LA_SUPPORT | cannot read analyst views | access denied | denied | True |

**7 of 7 checks passed.**
