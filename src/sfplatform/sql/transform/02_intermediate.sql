-- =====================================================================
-- 02 INTERMEDIATE: summaries per student, ready to join
-- =====================================================================
-- Portable SQL (Snowflake and DuckDB). Aggregate FILTER clauses are written
-- as CASE expressions and COUNT_IF, which both platforms support.

CREATE SCHEMA IF NOT EXISTS intermediate;

-- Online engagement per student per presentation.
CREATE OR REPLACE TABLE intermediate.student_engagement AS
SELECT
    code_module,
    code_presentation,
    id_student,
    sum(clicks)                                                       AS total_clicks,
    count(DISTINCT activity_day)                                      AS active_days,
    count(DISTINCT id_site)                                           AS distinct_resources,
    sum(CASE WHEN activity_day < 0 THEN clicks END)                   AS clicks_before_start,
    sum(CASE WHEN activity_day BETWEEN 0 AND 27 THEN clicks END)      AS clicks_first_4_weeks,
    min(activity_day)                                                 AS first_active_day,
    max(activity_day)                                                 AS last_active_day
FROM staging.student_vle
GROUP BY code_module, code_presentation, id_student;

-- Weekly clicks per student (week 0 starts on the presentation start day).
CREATE OR REPLACE TABLE intermediate.student_weekly_clicks AS
SELECT
    code_module,
    code_presentation,
    id_student,
    CAST(floor(activity_day / 7) AS INTEGER)                          AS week,
    sum(clicks)                                                       AS clicks
FROM staging.student_vle
WHERE activity_day >= 0
GROUP BY code_module, code_presentation, id_student, CAST(floor(activity_day / 7) AS INTEGER);

-- Assessment results per student per presentation. Exams are kept separate
-- from coursework because exams come at the very end.
CREATE OR REPLACE TABLE intermediate.student_assessment_summary AS
WITH joined AS (
    SELECT
        a.code_module,
        a.code_presentation,
        sa.id_student,
        a.id_assessment,
        a.assessment_type,
        a.due_day,
        sa.submitted_day,
        sa.score,
        sa.is_banked
    FROM staging.student_assessments AS sa
    JOIN staging.assessments AS a
        ON sa.id_assessment = a.id_assessment
),
first_scored AS (
    -- Score on the first coursework item due. Ties on the due day are broken
    -- by the assessment id, so the result is the same on every platform.
    SELECT code_module, code_presentation, id_student, score AS first_coursework_score
    FROM (
        SELECT
            code_module, code_presentation, id_student, score,
            row_number() OVER (
                PARTITION BY code_module, code_presentation, id_student
                ORDER BY due_day, id_assessment
            ) AS rn
        FROM joined
        WHERE assessment_type <> 'Exam' AND score IS NOT NULL
    ) AS ranked
    WHERE rn = 1
),
summary AS (
    SELECT
        code_module,
        code_presentation,
        id_student,
        count_if(assessment_type <> 'Exam')                           AS n_coursework_submitted,
        avg(CASE WHEN assessment_type <> 'Exam' THEN score END)       AS mean_coursework_score,
        avg(CASE WHEN assessment_type = 'Exam' THEN score END)        AS exam_score,
        count_if(
            assessment_type <> 'Exam'
            AND NOT is_banked
            AND submitted_day > due_day
        )                                                             AS n_late_submissions
    FROM joined
    GROUP BY code_module, code_presentation, id_student
)
SELECT s.*, f.first_coursework_score
FROM summary AS s
LEFT JOIN first_scored AS f
    ON  s.code_module = f.code_module
    AND s.code_presentation = f.code_presentation
    AND s.id_student = f.id_student;
