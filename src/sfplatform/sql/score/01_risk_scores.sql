-- =====================================================================
-- SCORE: early-warning risk scores, computed inside the warehouse
-- =====================================================================
-- The model is compiled to a SQL expression from the fitted pipeline of
-- the student-retention-model repository (model version {{model_version}}).
-- A student is flagged when the score reaches their module's threshold:
-- the top {{capacity_pct}}% of each module, as in the model's design.
-- Portable SQL (Snowflake and DuckDB).

CREATE SCHEMA IF NOT EXISTS scoring;

CREATE OR REPLACE TABLE scoring.risk_scores AS
WITH thresholds AS (
    SELECT code_module, threshold
    FROM (VALUES {{threshold_rows}}) AS t (code_module, threshold)
),
scored AS (
    SELECT
        f.code_module,
        f.code_presentation,
        f.id_student,
        {{score_expr}} AS score
    FROM scoring.features AS f
)
SELECT
    s.code_module,
    s.code_presentation,
    s.id_student,
    s.score,
    {{risk_expr}}                                            AS risk,
    coalesce(t.threshold, {{overall_threshold}})             AS threshold,
    s.score >= coalesce(t.threshold, {{overall_threshold}})  AS flagged,
    '{{model_version}}'                                      AS model_version,
    current_timestamp                                        AS scored_at
FROM scored AS s
LEFT JOIN thresholds AS t
    ON s.code_module = t.code_module;
