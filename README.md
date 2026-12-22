# snowflake-analytics-platform

**A governed, automated Snowflake platform for learning analytics, verified
against a second engine.**

This repository takes the learning analytics pipeline and the early-warning
model from the two companion projects and runs them in Snowflake, the way an
institutional data team would: separate roles with least privilege, a cost
guardrail, classification-based masking of personal data, row-level access
for support staff, an incremental task graph, and the model scored inside the
warehouse. Every claim is checked: the platform's tables are reconciled cell by
cell against DuckDB, the warehouse scores against scikit-learn, and each role's
access against what it should see.

| Companion repository | Role here |
| --- | --- |
| [learning-analytics-pipeline](https://github.com/karunaredz/learning-analytics-pipeline) | the SQL models and the source data |
| [student-retention-model](https://github.com/karunaredz/student-retention-model) | the trained model, compiled to SQL |

## Architecture

```mermaid
flowchart LR
    F[OULAD files<br/>SHA-256 recorded] -->|PUT + COPY INTO| R[(raw)]
    R --> S[(staging)] --> I[(intermediate)] --> M[(mart)]
    M --> FE[(scoring.features)] --> SC[(scoring.risk_scores)]
    M --> AV[analytics<br/>secure views] --> AN([LA_ANALYST<br/>masked])
    SC --> SV[support<br/>secure view] --> SU([LA_SUPPORT<br/>own modules])
    G[governance<br/>tags + policies] -.-> AV
    G -.-> SV
    L[(landing table)] --> ST{{stream}} --> T1[t_ingest] --> T2[t_refresh] --> T3[t_score]
    M -. same SQL .-> D[(DuckDB<br/>reference)]
```

| Layer | What it shows |
| --- | --- |
| **Access** | four roles with separated duties: the engineer builds data but cannot change policies; the governor owns policies but not data; analysts and support staff see only secure views |
| **Cost** | X-Small warehouse that suspends after 60 idle seconds; a resource monitor that suspends it at the monthly quota; every query tagged with the step that ran it |
| **Loading** | internal stage, file format, `COPY INTO` with `ON_ERROR = ABORT_STATEMENT`; row counts checked against the files |
| **Transformation** | the pipeline's SQL rewritten in a dialect that runs unchanged on Snowflake and DuckDB |
| **Governance** | tag-based masking of protected characteristics; a row access policy driven by a mapping table; secure views, so policies survive table rebuilds |
| **Automation** | append-only stream on a landing table; a three-task graph (ingest, refresh, score) calling Snowflake Scripting procedures |
| **Machine learning** | the logistic regression pipeline compiled to a SQL expression and to a Python UDF; checked with the Snowpark DataFrame API |
| **Operations** | zero-copy cloning, Time Travel restore, UNDROP |

## Verification

Each step writes a report to [`reports/`](reports/).

| Check | How | Report |
| --- | --- | --- |
| Load is complete | rows loaded equal the data lines in each file | `load.md` |
| Platform adds no error | every row and cell of the marts, features and scores compared with a DuckDB build of the same SQL on the same files | `reconciliation.md` |
| Model scored correctly | SQL expression and Python UDF compared with scikit-learn on every student | `scoring.md` |
| Access is as designed | queries run as each role, with secondary roles off | `governance.md` |
| Incremental run is correct | latest weeks of activity held back, delivered through the stream and task graph; totals must equal the full load | `automation.md` |
| Recovery works | clone, accidental delete, Time Travel restore, UNDROP | `operations.md` |
| Cost is known | warehouse metering and time by step | `cost.md` |

Before any Snowflake run, the offline tests check that the portable SQL gives
exactly the tables of the original DuckDB pipeline, that the compiled model
matches scikit-learn to within 1e-12, and that every Snowflake statement
parses. On the full dataset, the portable SQL reproduces every cell of the
original pipeline's mart tables (over 950,000 cells) and the repository's
feature table, and the compiled model matches scikit-learn to within 1e-15.

## Design decisions

- **One SQL, two engines.** DuckDB-only syntax (aggregate `FILTER`, `GROUP BY
  ALL`, `arg_min`) was rewritten with constructs both engines share. The same
  files then serve as the specification, the local test and the cloud build,
  and reconciliation can demand exact equality.
- **Policies on secure views, not tables.** `CREATE OR REPLACE TABLE` drops
  column tags and policies. Attaching them to views that outlive each rebuild
  keeps protection continuous.
- **Tag-based masking.** Masking follows classification: tag a new column as a
  protected characteristic and it is masked everywhere, without a new policy.
- **Secondary roles are switched off in access tests.** By default Snowflake
  applies all of a user's granted roles; a test that forgot this would pass for
  the wrong reason.
- **Model compiled, not shipped.** A linear model is a formula. Scoring it in
  SQL needs no runtime, no package versions and no data movement, and it is
  auditable line by line. A Python UDF is kept for comparison and for models
  that are not linear.
- **Determinism.** The first coursework score breaks ties on due day by
  assessment id, so the result cannot depend on the engine's row order.
- **Exact rounding.** The first reconciliation found 15 of 6,404 cells in
  `mart.weekly_engagement` that differed by 0.01. Each was an exact half (for
  example 10.825): Snowflake divides in exact decimals and rounds it up, while
  DuckDB divides in binary floating point, stores 10.82499..., and rounds it
  down. The average is now rounded with integer arithmetic, which gives the
  same answer on any engine, and the fix was carried back to the original
  pipeline.

More detail is in [`docs/method.md`](docs/method.md).

## Run it

You need a Snowflake account with key-pair authentication set up in
`~/.snowflake/connections.toml`, [uv](https://docs.astral.sh/uv/), and the two
companion repositories cloned beside this one (the data from
`learning-analytics-pipeline`, the trained model from `student-retention-model`).

```bash
git clone https://github.com/karunaredz/snowflake-analytics-platform.git
cd snowflake-analytics-platform
uv sync

uv run pytest           # offline: no Snowflake needed
uv run sfp all          # every step, in order
uv run sfp teardown --yes
```

Steps can also be run one at a time: `setup`, `load`, `build`, `score`,
`govern`, `verify-governance`, `reconcile`, `automate`, `ops`, `cost`.
Settings such as the connection name and credit quota can be changed with
environment variables (see `src/sfplatform/config.py`).

## Project layout

```
src/sfplatform/
    sql/setup/       roles, warehouse, resource monitor, database
    sql/load/        file format, stage, raw tables
    sql/transform/   portable SQL: staging, intermediate, marts, features
    sql/govern/      secure views, tags, masking and row access policies
    sql/score/       risk scores from the compiled model
    model_export.py  scikit-learn pipeline to SQL and to a Python UDF
    steps.py         each platform step and its report
    reconcile.py     DuckDB reference build and cell-by-cell comparison
    sf.py            connection, statement runner, query tags
    cli.py           the `sfp` command
tests/               offline tests
reports/             written by each step
docs/method.md       design and references
```

## Data and licence

Open University Learning Analytics Dataset: Kuzilek, J., Hlosta, M. and
Zdrahal, Z. (2017). *Scientific Data*, 4, 170171.
https://doi.org/10.1038/sdata.2017.171 (CC BY 4.0). The data are not stored in
this repository.

Code: MIT. See [LICENSE](LICENSE).
