# Design and methods

## 1. Purpose

A university's planning office runs student data through a cloud warehouse
and must answer three questions about it at any time: are the numbers right,
who can see what, and what does it cost? This project builds such a platform
on public data and answers each question with a test rather than an assertion.

## 2. Access model

| Role | Can | Cannot |
| --- | --- | --- |
| LA_ENGINEER | create the database; load, build, score; run tasks | create or change masking, row access or tags |
| LA_GOVERNOR | own tags and policies; maintain the module access mapping | build or change data |
| LA_ANALYST | read the analytics secure views | read base tables; see protected characteristics |
| LA_SUPPORT | read risk scores for assigned modules | read other modules or the analytics views |

Account privileges are given to the single role that needs each one
(`APPLY MASKING POLICY` to the governor only, `EXECUTE TASK` to the engineer
only). All roles roll up to SYSADMIN, following Snowflake's recommended
hierarchy, so administrators keep oversight.

**Separation of duties.** The person who can change the data cannot change who
sees it, and the reverse. A mistake or a misuse then needs two roles.

**Masking.** Columns are classified with a tag
(`governance.protected_characteristic`: gender, age, deprivation, disability,
location). Masking policies are attached to the tag, not to columns, so any
column carrying the tag is masked by type: text becomes `***`, booleans become
NULL. Identifiers and outcomes carry a second, descriptive tag (`data_class`).

**Row access.** The support view carries a row access policy that looks up the
querying role in `governance.module_access`. Changing a support team's modules
is a row in a table, not a code change.

**Why views.** Rebuilding a table with `CREATE OR REPLACE` removes its column
tags and policies. The analytics and support schemas hold secure views over the
mart and scoring tables, and the policies sit on the views, which persist
across rebuilds. Secure views also hide their definitions from the roles that
query them.

**Testing access.** Snowflake activates all of a user's granted roles as
secondary roles by default. The access tests therefore run each role with
`USE SECONDARY ROLES NONE`; otherwise a user who also holds the engineer role
would see unmasked data while acting as an analyst, and a masking test could
pass for the wrong reason.

## 3. Cost control

- One X-Small warehouse, auto-suspended after 60 seconds idle and resumed on
  demand.
- A resource monitor with a monthly credit quota: notify at 75%, suspend at
  100%, suspend immediately at 110%.
- Every query carries a `QUERY_TAG` naming the step (`sfp:load`, `sfp:build`,
  and so on; `sfp:task` inside tasks). Credits are billed per warehouse, so
  credits by step are estimated from each step's share of execution time.
- Tasks are suspended after the demonstration, so nothing runs on a schedule.

## 4. Portable SQL

The pipeline's SQL was first written for DuckDB. Five constructs were changed
so the same files run on both engines:

| DuckDB | Portable form |
| --- | --- |
| `sum(x) FILTER (WHERE c)` | `sum(CASE WHEN c THEN x END)` |
| `count(*) FILTER (WHERE c)` | `count_if(c)` |
| `arg_min(score, due_day)` | `row_number() OVER (... ORDER BY due_day, id_assessment) = 1` |
| `GROUP BY ALL`, `ORDER BY ALL` | explicit column lists |
| `JOIN ... USING` inside aggregates | explicit `ON` conditions where names are ambiguous |

The change from `arg_min` also fixes a latent problem: when two coursework
items share the earliest due day, `arg_min` may return either score, so the
result could depend on row order. Ordering by assessment id makes it
deterministic.

## 5. Reconciliation

The DuckDB reference is built on the same machine from the same CSV files with
the same SQL. Each reconciled table is pulled from both engines, rows are
matched on the table's key, and every cell is compared: text exactly, numbers
with a relative tolerance of 1e-9 (absolute 1e-9 near zero), booleans as 0/1.
The report counts rows found in only one engine, cells compared, cells that
differ, the column with most differences, and the largest numeric difference.

Agreement across two independent engines shows that the loading (file format,
quoting, missing-value codes), the SQL and the platform add no error.

The check earned its place on the first run. Fifteen of 6,404 cells of
`mart.weekly_engagement` differed by exactly 0.01. Each was a value exactly
half-way between two cents, such as 3,897 clicks over 360 students (10.825).
Snowflake divides integers in exact decimal arithmetic and rounds half up;
DuckDB divides in binary floating point, where 10.825 is stored as
10.82499999..., and rounds down. Neither engine is wrong about its own
arithmetic, but a published figure should not depend on the engine. The mean
is now computed as floor((200 * clicks + n) / (2n)) / 100, which is exact
half-up rounding in integer arithmetic on both engines, and the same change was
made in the original pipeline.

## 6. Scoring in the warehouse

The early-warning model is a scikit-learn pipeline: median imputation with
missing-value indicators, standardisation, one-hot encoding and L2-penalised
logistic regression. Each step is an affine map or an indicator, so the model
reduces to

    logit = b0 + sum_j w_j (coalesce(x_j, m_j) - mu_j) / s_j
               + sum_j w'_j (1[x_j is NULL] - mu'_j) / s'_j
               + sum_k w_k 1[category = level_k]
    score = 1 / (1 + exp(-logit))

with every constant read from the fitted pipeline (`reports/model_spec.json`).
Unknown categories contribute zero, exactly as scikit-learn's
`handle_unknown="ignore"` does. Platt and isotonic calibration compile to SQL
as well (a logistic map and a piecewise-linear CASE expression).

The same model is registered as a Python UDF with no package dependencies.
Both are compared with scikit-learn's `predict_proba` on every student. The
features, SQL scores and UDF scores are joined in Snowflake with the Snowpark
DataFrame API and pulled out once for the comparison. A
tree-based model cannot be compiled this way; the compiler refuses it rather
than approximating.

Students are flagged against their module's threshold, the top 20% of each
module as set by the model's design, so the flag rule in the warehouse is the
same as in the model's API.

## 7. Incremental processing

New activity arrives in a landing table. An append-only stream records rows
not yet processed. The task graph is:

1. `t_ingest`, scheduled weekly and run only when the stream has data, appends
   the new rows to `raw.student_vle` (reading the stream advances its offset);
2. `t_refresh` calls a Snowflake Scripting procedure that rebuilds staging,
   intermediate and mart tables from the same SQL files;
3. `t_score` rebuilds the features and risk scores.

The test holds back the activity of the October 2014 presentations from day
200 onwards, rebuilds without it, then delivers it through the landing table
and runs the graph. The raw row count, total clicks and the sum of all risk
scores must equal those of the full load, and the stream must be empty
afterwards.

## 8. Recovery

The mart schema is cloned without copying data. In the clone, rows are deleted
and restored with Time Travel (`CLONE ... BEFORE (STATEMENT => <query id>)`),
and a dropped table is recovered with `UNDROP`. The clone is then removed.

## 9. Limitations

- A trial or Standard account keeps one day of Time Travel; production would
  set a longer retention on the marts.
- Credits by step are an estimate; Snowflake meters warehouses, not queries.
- The module mapping for row access is a demonstration assignment.
- Dynamic tables could replace the refresh procedure; explicit tasks were used
  so each step and its order are visible.

## References

Kuzilek, J., Hlosta, M., and Zdrahal, Z. (2017). Open University Learning
Analytics dataset. *Scientific Data*, 4, 170171.
https://doi.org/10.1038/sdata.2017.171

Snowflake documentation, consulted for: access control and role hierarchy;
tag-based masking policies; row access policies; secure views; streams and
tasks; resource monitors; Time Travel and cloning; query tags.
https://docs.snowflake.com
