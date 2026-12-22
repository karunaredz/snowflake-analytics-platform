-- =====================================================================
-- LOAD: file format, stage and raw tables
-- =====================================================================
-- Raw tables keep every value as text, exactly as received, so the
-- original values stay available for checking. The activity log (10.6
-- million rows of plain numbers) is loaded with number types.

USE ROLE {{engineer_role}};
USE WAREHOUSE {{warehouse}};
USE DATABASE {{database}};
USE SCHEMA raw;

CREATE OR REPLACE FILE FORMAT raw.oulad_csv
    TYPE = CSV
    SKIP_HEADER = 1
    FIELD_OPTIONALLY_ENCLOSED_BY = '"'
    ERROR_ON_COLUMN_COUNT_MISMATCH = TRUE
    COMMENT = 'OULAD CSV files: header row, quoted fields';

CREATE STAGE IF NOT EXISTS raw.oulad_stage
    FILE_FORMAT = raw.oulad_csv
    COMMENT = 'Internal stage for the OULAD files';

CREATE OR REPLACE TABLE raw.courses (
    code_module VARCHAR, code_presentation VARCHAR, module_presentation_length VARCHAR
);
CREATE OR REPLACE TABLE raw.assessments (
    code_module VARCHAR, code_presentation VARCHAR, id_assessment VARCHAR,
    assessment_type VARCHAR, date VARCHAR, weight VARCHAR
);
CREATE OR REPLACE TABLE raw.vle (
    id_site VARCHAR, code_module VARCHAR, code_presentation VARCHAR,
    activity_type VARCHAR, week_from VARCHAR, week_to VARCHAR
);
CREATE OR REPLACE TABLE raw.student_info (
    code_module VARCHAR, code_presentation VARCHAR, id_student VARCHAR, gender VARCHAR,
    region VARCHAR, highest_education VARCHAR, imd_band VARCHAR, age_band VARCHAR,
    num_of_prev_attempts VARCHAR, studied_credits VARCHAR, disability VARCHAR,
    final_result VARCHAR
);
CREATE OR REPLACE TABLE raw.student_registration (
    code_module VARCHAR, code_presentation VARCHAR, id_student VARCHAR,
    date_registration VARCHAR, date_unregistration VARCHAR
);
CREATE OR REPLACE TABLE raw.student_assessment (
    id_assessment VARCHAR, id_student VARCHAR, date_submitted VARCHAR,
    is_banked VARCHAR, score VARCHAR
);
CREATE OR REPLACE TABLE raw.student_vle (
    code_module VARCHAR, code_presentation VARCHAR, id_student INTEGER,
    id_site INTEGER, date INTEGER, sum_click INTEGER
);
