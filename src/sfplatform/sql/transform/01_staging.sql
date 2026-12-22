-- =====================================================================
-- 01 STAGING: clean names, correct types, explicit missing values
-- =====================================================================
-- Portable SQL: the same file runs on Snowflake and on DuckDB, so the
-- results of the two platforms can be reconciled row for row.
-- One staging table per raw table. Rules applied here:
--   * "?" in the raw files means "not recorded": it becomes NULL.
--   * Text numbers become integers or decimals.
--   * Known label problems are fixed (see the data quality report).
-- No rows are removed at this stage.

CREATE SCHEMA IF NOT EXISTS staging;

-- Course presentations (a module run in a given period).
CREATE OR REPLACE TABLE staging.courses AS
SELECT
    code_module,
    code_presentation,
    CAST(left(code_presentation, 4) AS INTEGER)                  AS presentation_year,
    CASE right(code_presentation, 1)
        WHEN 'B' THEN 'February'
        WHEN 'J' THEN 'October'
    END                                                          AS start_month,
    CAST(module_presentation_length AS INTEGER)                  AS length_days
FROM raw.courses;

-- Assessments. "date" is the due day, counted from the presentation start.
CREATE OR REPLACE TABLE staging.assessments AS
SELECT
    CAST(id_assessment AS INTEGER)                               AS id_assessment,
    code_module,
    code_presentation,
    assessment_type,                                             -- TMA, CMA or Exam
    TRY_CAST(NULLIF(date, '?') AS INTEGER)                       AS due_day,
    CAST(weight AS DOUBLE)                                       AS weight
FROM raw.assessments;

-- Online learning resources (pages, quizzes, forums...).
CREATE OR REPLACE TABLE staging.vle_sites AS
SELECT
    CAST(id_site AS INTEGER)                                     AS id_site,
    code_module,
    code_presentation,
    activity_type,
    TRY_CAST(NULLIF(week_from, '?') AS INTEGER)                  AS week_from,
    TRY_CAST(NULLIF(week_to, '?') AS INTEGER)                    AS week_to
FROM raw.vle;

-- Students: one row per student per presentation.
CREATE OR REPLACE TABLE staging.students AS
SELECT
    code_module,
    code_presentation,
    CAST(id_student AS INTEGER)                                  AS id_student,
    gender,
    region,
    highest_education,
    -- Fix the label "10-20" (all other bands end in %) and mark "?" as missing.
    CASE
        WHEN imd_band = '?'     THEN NULL
        WHEN imd_band = '10-20' THEN '10-20%'
        ELSE imd_band
    END                                                          AS imd_band,
    age_band,
    CAST(num_of_prev_attempts AS INTEGER)                        AS num_of_prev_attempts,
    CAST(studied_credits AS INTEGER)                             AS studied_credits,
    disability = 'Y'                                             AS has_disability,
    final_result                                                 -- Distinction, Pass, Fail, Withdrawn
FROM raw.student_info;

-- Registration and withdrawal days, counted from the presentation start
-- (negative = before the start).
CREATE OR REPLACE TABLE staging.registrations AS
SELECT
    code_module,
    code_presentation,
    CAST(id_student AS INTEGER)                                  AS id_student,
    TRY_CAST(NULLIF(date_registration, '?') AS INTEGER)          AS registration_day,
    TRY_CAST(NULLIF(date_unregistration, '?') AS INTEGER)        AS unregistration_day
FROM raw.student_registration;

-- Assessment submissions and scores (0 to 100).
CREATE OR REPLACE TABLE staging.student_assessments AS
SELECT
    CAST(id_assessment AS INTEGER)                               AS id_assessment,
    CAST(id_student AS INTEGER)                                  AS id_student,
    CAST(date_submitted AS INTEGER)                              AS submitted_day,
    is_banked = '1'                                              AS is_banked,
    TRY_CAST(NULLIF(score, '?') AS DOUBLE)                       AS score
FROM raw.student_assessment;

-- Online activity. The raw log can hold several rows for the same student,
-- resource and day, so clicks are added up to one row per student, resource
-- and day.
CREATE OR REPLACE TABLE staging.student_vle AS
SELECT
    code_module,
    code_presentation,
    id_student,
    id_site,
    date                                                         AS activity_day,
    sum(sum_click)                                               AS clicks
FROM raw.student_vle
GROUP BY code_module, code_presentation, id_student, id_site, date;
