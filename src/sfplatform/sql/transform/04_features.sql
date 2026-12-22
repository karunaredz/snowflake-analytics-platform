-- =====================================================================
-- 04 FEATURES: one row per student enrolled on the prediction day
-- =====================================================================
-- Portable SQL (Snowflake and DuckDB), the same definitions as the
-- student-retention-model repository. Only information available before
-- day {{cutoff}} is used.

CREATE SCHEMA IF NOT EXISTS scoring;

CREATE OR REPLACE TABLE scoring.features AS
WITH population AS (
    SELECT *
    FROM mart.student_outcomes
    WHERE coalesce(registration_day, -999) < {{cutoff}}
      AND (unregistration_day IS NULL OR unregistration_day >= {{cutoff}})
),
activity AS (
    SELECT
        code_module, code_presentation, id_student,
        sum(CASE WHEN activity_day < 0 THEN clicks END)                       AS clicks_before_start,
        sum(CASE WHEN activity_day >= 0 THEN clicks END)                      AS clicks_to_date,
        count(DISTINCT CASE WHEN activity_day >= 0 THEN activity_day END)     AS active_days_to_date,
        count(DISTINCT id_site)                                               AS resources_to_date,
        max(activity_day)                                                     AS last_active_day,
        sum(CASE WHEN activity_day >= {{cutoff}} - 14 THEN clicks END)        AS clicks_last_2_weeks
    FROM staging.student_vle
    WHERE activity_day < {{cutoff}}
    GROUP BY code_module, code_presentation, id_student
),
due AS (
    SELECT code_module, code_presentation, id_assessment, due_day
    FROM staging.assessments
    WHERE assessment_type <> 'Exam' AND due_day < {{cutoff}}
),
n_due AS (
    SELECT code_module, code_presentation, count(*) AS n_due_to_date
    FROM due
    GROUP BY code_module, code_presentation
),
submissions AS (
    SELECT
        d.code_module, d.code_presentation, s.id_student,
        count(*)                                                              AS n_submitted_to_date,
        avg(s.score)                                                          AS mean_score_to_date,
        count_if(s.submitted_day > d.due_day)                                 AS n_late_to_date
    FROM due AS d
    JOIN staging.student_assessments AS s
        ON d.id_assessment = s.id_assessment
    WHERE s.submitted_day < {{cutoff}}
    GROUP BY d.code_module, d.code_presentation, s.id_student
)
SELECT
    p.code_module,
    p.code_presentation,
    p.id_student,
    p.gender,
    p.age_band,
    coalesce(p.imd_band, 'Unknown')                                           AS imd_band,
    CASE WHEN p.has_disability THEN 'Yes' ELSE 'No' END                       AS has_disability,
    p.highest_education,
    p.num_of_prev_attempts,
    p.studied_credits,
    p.registration_day,
    coalesce(a.clicks_before_start, 0)                                        AS clicks_before_start,
    coalesce(a.clicks_to_date, 0)                                             AS clicks_to_date,
    coalesce(a.active_days_to_date, 0)                                        AS active_days_to_date,
    coalesce(a.resources_to_date, 0)                                          AS resources_to_date,
    {{cutoff}} - a.last_active_day                                            AS days_since_last_active,
    coalesce(a.clicks_last_2_weeks, 0)                                        AS clicks_last_2_weeks,
    coalesce(n.n_due_to_date, 0)                                              AS n_due_to_date,
    coalesce(s.n_submitted_to_date, 0)                                        AS n_submitted_to_date,
    coalesce(n.n_due_to_date, 0) - coalesce(s.n_submitted_to_date, 0)         AS n_missing_to_date,
    s.mean_score_to_date,
    coalesce(s.n_late_to_date, 0)                                             AS n_late_to_date,
    p.final_result,
    NOT p.is_pass                                                             AS at_risk
FROM population AS p
LEFT JOIN activity AS a
    ON  p.code_module = a.code_module
    AND p.code_presentation = a.code_presentation
    AND p.id_student = a.id_student
LEFT JOIN submissions AS s
    ON  p.code_module = s.code_module
    AND p.code_presentation = s.code_presentation
    AND p.id_student = s.id_student
LEFT JOIN n_due AS n
    ON  p.code_module = n.code_module
    AND p.code_presentation = n.code_presentation;
