-- =====================================================================
-- GOVERN 2: classification tags, masking and row access
-- =====================================================================
-- Owned by the governance role. The engineer can build and replace data,
-- but cannot change who sees what.
--
-- Masking is tag-based: a column tagged as a protected characteristic is
-- masked for every role outside the pipeline and governance roles, whatever
-- table or view it is in. Classifying a new column is then enough to
-- protect it.

USE ROLE {{governor_role}};
USE WAREHOUSE {{warehouse}};
USE DATABASE {{database}};

CREATE SCHEMA IF NOT EXISTS governance COMMENT = 'Tags, policies and access mappings';
USE SCHEMA governance;

CREATE TAG IF NOT EXISTS governance.protected_characteristic
    ALLOWED_VALUES 'gender', 'age', 'deprivation', 'disability', 'location'
    COMMENT = 'Personal characteristic: masked outside the pipeline and governance roles';

CREATE TAG IF NOT EXISTS governance.data_class
    ALLOWED_VALUES 'identifier', 'outcome', 'derived_risk'
    COMMENT = 'Classification of other sensitive columns (not masked)';

-- Masking policies. IF NOT EXISTS plus ALTER keeps the policy in place on
-- re-runs: a policy in use cannot be replaced.
CREATE MASKING POLICY IF NOT EXISTS governance.mask_text AS (val STRING) RETURNS STRING ->
    CASE WHEN IS_ROLE_IN_SESSION('{{engineer_role}}') OR IS_ROLE_IN_SESSION('{{governor_role}}')
         THEN val ELSE '***' END;
ALTER MASKING POLICY governance.mask_text SET BODY ->
    CASE WHEN IS_ROLE_IN_SESSION('{{engineer_role}}') OR IS_ROLE_IN_SESSION('{{governor_role}}')
         THEN val ELSE '***' END;

CREATE MASKING POLICY IF NOT EXISTS governance.mask_boolean AS (val BOOLEAN) RETURNS BOOLEAN ->
    CASE WHEN IS_ROLE_IN_SESSION('{{engineer_role}}') OR IS_ROLE_IN_SESSION('{{governor_role}}')
         THEN val ELSE NULL END;
ALTER MASKING POLICY governance.mask_boolean SET BODY ->
    CASE WHEN IS_ROLE_IN_SESSION('{{engineer_role}}') OR IS_ROLE_IN_SESSION('{{governor_role}}')
         THEN val ELSE NULL END;

-- Attach both policies to the tag. On a re-run they are already attached,
-- and Snowflake reports that as an error, which is safe to skip.
-- allow-error
ALTER TAG governance.protected_characteristic SET
    MASKING POLICY governance.mask_text,
    MASKING POLICY governance.mask_boolean;

-- Classify the columns of the analyst view.
ALTER VIEW analytics.student_outcomes MODIFY COLUMN gender
    SET TAG governance.protected_characteristic = 'gender';
ALTER VIEW analytics.student_outcomes MODIFY COLUMN age_band
    SET TAG governance.protected_characteristic = 'age';
ALTER VIEW analytics.student_outcomes MODIFY COLUMN imd_band
    SET TAG governance.protected_characteristic = 'deprivation';
ALTER VIEW analytics.student_outcomes MODIFY COLUMN has_disability
    SET TAG governance.protected_characteristic = 'disability';
ALTER VIEW analytics.student_outcomes MODIFY COLUMN region
    SET TAG governance.protected_characteristic = 'location';
ALTER VIEW analytics.student_outcomes MODIFY COLUMN id_student
    SET TAG governance.data_class = 'identifier';
ALTER VIEW analytics.student_outcomes MODIFY COLUMN final_result
    SET TAG governance.data_class = 'outcome';
ALTER VIEW support.risk_scores MODIFY COLUMN risk
    SET TAG governance.data_class = 'derived_risk';

-- Row access: which role may see which module's risk scores.
CREATE TABLE IF NOT EXISTS governance.module_access (
    role_name   VARCHAR NOT NULL,
    code_module VARCHAR NOT NULL
) COMMENT = 'Which support role may see which module';
DELETE FROM governance.module_access;
INSERT INTO governance.module_access (role_name, code_module) VALUES {{support_modules}};

CREATE ROW ACCESS POLICY IF NOT EXISTS governance.module_rows AS (module STRING) RETURNS BOOLEAN ->
    IS_ROLE_IN_SESSION('{{engineer_role}}')
    OR IS_ROLE_IN_SESSION('{{governor_role}}')
    OR EXISTS (
        SELECT 1 FROM governance.module_access AS m
        WHERE m.code_module = module AND m.role_name = CURRENT_ROLE()
    );

ALTER VIEW support.risk_scores DROP ALL ROW ACCESS POLICIES;
ALTER VIEW support.risk_scores ADD ROW ACCESS POLICY governance.module_rows ON (code_module);
