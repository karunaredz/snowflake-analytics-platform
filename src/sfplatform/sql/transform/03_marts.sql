-- =====================================================================
-- 03 MARTS: analysis-ready tables for reporting and modelling
-- =====================================================================
-- Portable SQL (Snowflake and DuckDB).

CREATE SCHEMA IF NOT EXISTS mart;

-- ---------------------------------------------------------------------
-- One row per student per presentation: the main analysis table.
-- ---------------------------------------------------------------------
-- Note for modelling: unregistration_day and final_result describe the END
-- of the presentation. A model that predicts outcomes early must not use
-- them (or any activity after its prediction date) as inputs.
CREATE OR REPLACE TABLE mart.student_outcomes AS
SELECT
    s.code_module,
    s.code_presentation,
    c.presentation_year,
    c.start_month,
    c.length_days,
    s.id_student,
    s.gender,
    s.region,
    s.highest_education,
    s.imd_band,
    s.age_band,
    s.num_of_prev_attempts,
    s.studied_credits,
    s.has_disability,
    r.registration_day,
    r.unregistration_day,
    s.final_result,
    s.final_result = 'Withdrawn'                                 AS is_withdrawn,
    s.final_result IN ('Pass', 'Distinction')                    AS is_pass,
    e.id_student IS NOT NULL                                     AS used_vle,
    coalesce(e.total_clicks, 0)                                  AS total_clicks,
    coalesce(e.active_days, 0)                                   AS active_days,
    coalesce(e.distinct_resources, 0)                            AS distinct_resources,
    coalesce(e.clicks_before_start, 0)                           AS clicks_before_start,
    coalesce(e.clicks_first_4_weeks, 0)                          AS clicks_first_4_weeks,
    e.first_active_day,
    e.last_active_day,
    coalesce(a.n_coursework_submitted, 0)                        AS n_coursework_submitted,
    a.mean_coursework_score,
    a.exam_score,
    coalesce(a.n_late_submissions, 0)                            AS n_late_submissions,
    a.first_coursework_score
FROM staging.students AS s
JOIN staging.courses AS c
    USING (code_module, code_presentation)
LEFT JOIN staging.registrations AS r
    USING (code_module, code_presentation, id_student)
LEFT JOIN intermediate.student_engagement AS e
    USING (code_module, code_presentation, id_student)
LEFT JOIN intermediate.student_assessment_summary AS a
    USING (code_module, code_presentation, id_student);

-- ---------------------------------------------------------------------
-- One row per presentation: outcome rates and engagement.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE mart.presentation_summary AS
SELECT
    code_module,
    code_presentation,
    any_value(presentation_year)                                 AS presentation_year,
    count(*)                                                     AS n_students,
    round(100 * avg((final_result = 'Distinction')::INT), 1)     AS pct_distinction,
    round(100 * avg((final_result = 'Pass')::INT), 1)            AS pct_pass,
    round(100 * avg((final_result = 'Fail')::INT), 1)            AS pct_fail,
    round(100 * avg(is_withdrawn::INT), 1)                       AS pct_withdrawn,
    round(avg(mean_coursework_score), 1)                         AS mean_coursework_score,
    median(total_clicks)                                         AS median_total_clicks,
    round(100 * avg((NOT used_vle)::INT), 1)                     AS pct_no_vle_activity
FROM mart.student_outcomes
GROUP BY code_module, code_presentation
ORDER BY code_module, code_presentation;

-- ---------------------------------------------------------------------
-- Average weekly clicks per student, by presentation and final result.
-- ---------------------------------------------------------------------
-- The denominator is ALL students in the group (including weeks with no
-- clicks), so the averages are fair across groups.
CREATE OR REPLACE TABLE mart.weekly_engagement AS
WITH group_sizes AS (
    SELECT code_module, code_presentation, final_result, count(*) AS n_students
    FROM mart.student_outcomes
    GROUP BY code_module, code_presentation, final_result
),
weekly AS (
    SELECT
        w.code_module,
        w.code_presentation,
        o.final_result,
        w.week,
        sum(w.clicks)                                            AS clicks
    FROM intermediate.student_weekly_clicks AS w
    JOIN mart.student_outcomes AS o
        USING (code_module, code_presentation, id_student)
    GROUP BY w.code_module, w.code_presentation, o.final_result, w.week
)
SELECT
    weekly.code_module,
    weekly.code_presentation,
    weekly.final_result,
    weekly.week,
    g.n_students,
    -- Rounded half up to 2 decimals with exact integer arithmetic, so every
    -- engine gives the same answer. Floating-point division can store 2.345
    -- as 2.34499..., which would round down on one engine and up on another.
    floor((200 * weekly.clicks + g.n_students) / (2 * g.n_students)) / 100
                                                                 AS mean_clicks_per_student
FROM weekly
JOIN group_sizes AS g
    USING (code_module, code_presentation, final_result)
ORDER BY weekly.code_module, weekly.code_presentation, weekly.final_result, weekly.week;

-- ---------------------------------------------------------------------
-- Outcomes by student group: an equity view.
-- ---------------------------------------------------------------------
-- Rates are suppressed (set to NULL) for groups under 10 students, so that
-- small groups cannot be singled out.
CREATE OR REPLACE TABLE mart.equity_outcomes AS
WITH long_form AS (
    SELECT 'gender' AS dimension, gender AS grp, is_withdrawn, is_pass,
           final_result = 'Fail' AS is_fail
    FROM mart.student_outcomes
    UNION ALL
    SELECT 'age_band', age_band, is_withdrawn, is_pass, final_result = 'Fail'
    FROM mart.student_outcomes
    UNION ALL
    SELECT 'imd_band', coalesce(imd_band, 'Unknown'), is_withdrawn, is_pass,
           final_result = 'Fail'
    FROM mart.student_outcomes
    UNION ALL
    SELECT 'highest_education', highest_education, is_withdrawn, is_pass,
           final_result = 'Fail'
    FROM mart.student_outcomes
    UNION ALL
    SELECT 'has_disability', CASE WHEN has_disability THEN 'Yes' ELSE 'No' END,
           is_withdrawn, is_pass, final_result = 'Fail'
    FROM mart.student_outcomes
)
SELECT
    dimension,
    grp                                                          AS "group",
    count(*)                                                     AS n_students,
    CASE WHEN count(*) >= 10 THEN round(100 * avg(is_pass::INT), 1) END      AS pct_pass,
    CASE WHEN count(*) >= 10 THEN round(100 * avg(is_fail::INT), 1) END      AS pct_fail,
    CASE WHEN count(*) >= 10 THEN round(100 * avg(is_withdrawn::INT), 1) END AS pct_withdrawn
FROM long_form
GROUP BY dimension, grp
ORDER BY dimension, grp;
