-- =====================================================================
-- SETUP: roles, warehouse, cost guardrail, database and access
-- =====================================================================
-- Run once by an account administrator. Safe to re-run.
--
-- Roles (least privilege, separation of duties):
--   {{engineer_role}}  builds and runs the pipeline; owns the data objects
--   {{governor_role}}  owns tags and policies; cannot change the pipeline
--   {{analyst_role}}   reads analysis views; personal data are masked
--   {{support_role}}   reads risk scores for assigned modules only
-- All four roll up to SYSADMIN, as Snowflake recommends.

USE ROLE ACCOUNTADMIN;

CREATE ROLE IF NOT EXISTS {{engineer_role}} COMMENT = 'Builds and runs the learning analytics pipeline';
CREATE ROLE IF NOT EXISTS {{governor_role}} COMMENT = 'Owns data classification tags and access policies';
CREATE ROLE IF NOT EXISTS {{analyst_role}}  COMMENT = 'Reads analysis views; personal data masked';
CREATE ROLE IF NOT EXISTS {{support_role}}  COMMENT = 'Reads risk scores for assigned modules only';

GRANT ROLE {{engineer_role}} TO ROLE SYSADMIN;
GRANT ROLE {{governor_role}} TO ROLE SYSADMIN;
GRANT ROLE {{analyst_role}}  TO ROLE SYSADMIN;
GRANT ROLE {{support_role}}  TO ROLE SYSADMIN;

-- The current user gets every role, so the access tests can switch between them.
-- The name is quoted, because a user name in lower case is case-sensitive.
SET my_user = '"' || CURRENT_USER() || '"';
GRANT ROLE {{engineer_role}} TO USER IDENTIFIER($my_user);
GRANT ROLE {{governor_role}} TO USER IDENTIFIER($my_user);
GRANT ROLE {{analyst_role}}  TO USER IDENTIFIER($my_user);
GRANT ROLE {{support_role}}  TO USER IDENTIFIER($my_user);

-- A small warehouse that suspends after one idle minute.
CREATE WAREHOUSE IF NOT EXISTS {{warehouse}}
    WAREHOUSE_SIZE = 'XSMALL'
    AUTO_SUSPEND = 60
    AUTO_RESUME = TRUE
    INITIALLY_SUSPENDED = TRUE
    COMMENT = 'Learning analytics pipeline';

-- Cost guardrail: notify at 75% of the monthly quota, stop at 100%.
CREATE OR REPLACE RESOURCE MONITOR {{monitor}}
    WITH CREDIT_QUOTA = {{credit_quota}}
    FREQUENCY = MONTHLY
    START_TIMESTAMP = IMMEDIATELY
    TRIGGERS
        ON 75 PERCENT DO NOTIFY
        ON 100 PERCENT DO SUSPEND
        ON 110 PERCENT DO SUSPEND_IMMEDIATE;
ALTER WAREHOUSE {{warehouse}} SET RESOURCE_MONITOR = {{monitor}};

GRANT USAGE, OPERATE, MONITOR ON WAREHOUSE {{warehouse}} TO ROLE {{engineer_role}};
GRANT USAGE ON WAREHOUSE {{warehouse}} TO ROLE {{governor_role}};
GRANT USAGE ON WAREHOUSE {{warehouse}} TO ROLE {{analyst_role}};
GRANT USAGE ON WAREHOUSE {{warehouse}} TO ROLE {{support_role}};

-- Account-level privileges, each given to the one role that needs it.
GRANT CREATE DATABASE ON ACCOUNT TO ROLE {{engineer_role}};
GRANT EXECUTE TASK ON ACCOUNT TO ROLE {{engineer_role}};
GRANT MONITOR USAGE ON ACCOUNT TO ROLE {{engineer_role}};
-- Read access to the ACCOUNT_USAGE views, for the cost report.
GRANT DATABASE ROLE SNOWFLAKE.USAGE_VIEWER TO ROLE {{engineer_role}};
GRANT APPLY MASKING POLICY ON ACCOUNT TO ROLE {{governor_role}};
GRANT APPLY ROW ACCESS POLICY ON ACCOUNT TO ROLE {{governor_role}};
GRANT APPLY TAG ON ACCOUNT TO ROLE {{governor_role}};

-- The engineer creates and owns the database and its schemas.
USE ROLE {{engineer_role}};
CREATE DATABASE IF NOT EXISTS {{database}}
    COMMENT = 'Open University Learning Analytics Dataset: pipeline, marts and risk scores';
USE DATABASE {{database}};
CREATE SCHEMA IF NOT EXISTS raw          COMMENT = 'Files as received, all text';
CREATE SCHEMA IF NOT EXISTS staging      COMMENT = 'Typed and cleaned';
CREATE SCHEMA IF NOT EXISTS intermediate COMMENT = 'Per-student summaries';
CREATE SCHEMA IF NOT EXISTS mart         COMMENT = 'Analysis tables';
CREATE SCHEMA IF NOT EXISTS scoring      COMMENT = 'Model features and risk scores';
CREATE SCHEMA IF NOT EXISTS ops          COMMENT = 'Procedures, streams and tasks';
CREATE SCHEMA IF NOT EXISTS analytics    COMMENT = 'Secure views for analysts';
CREATE SCHEMA IF NOT EXISTS support      COMMENT = 'Secure views for student support';

GRANT USAGE ON DATABASE {{database}} TO ROLE {{governor_role}};
GRANT USAGE ON DATABASE {{database}} TO ROLE {{analyst_role}};
GRANT USAGE ON DATABASE {{database}} TO ROLE {{support_role}};
GRANT CREATE SCHEMA ON DATABASE {{database}} TO ROLE {{governor_role}};

-- Analysts and support staff see only their schemas of secure views.
GRANT USAGE ON SCHEMA analytics TO ROLE {{analyst_role}};
GRANT USAGE ON SCHEMA support   TO ROLE {{support_role}};
GRANT USAGE ON SCHEMA analytics TO ROLE {{governor_role}};
GRANT USAGE ON SCHEMA support   TO ROLE {{governor_role}};
