-- =====================================================================
-- GOVERN 1: secure views, the only objects analysts and support staff see
-- =====================================================================
-- The pipeline replaces its tables on every build, and a replaced table
-- loses the tags and policies on its columns. Policies are therefore
-- attached to these views, which stay in place across rebuilds.
-- Secure views also hide their definitions from the roles that query them.

USE ROLE {{engineer_role}};
USE WAREHOUSE {{warehouse}};
USE DATABASE {{database}};

CREATE OR REPLACE SECURE VIEW analytics.student_outcomes
    COMMENT = 'One row per student per presentation; personal characteristics masked for analysts'
AS SELECT * FROM mart.student_outcomes;

CREATE OR REPLACE SECURE VIEW analytics.presentation_summary
    COMMENT = 'Outcome rates and engagement per presentation'
AS SELECT * FROM mart.presentation_summary;

CREATE OR REPLACE SECURE VIEW analytics.equity_outcomes
    COMMENT = 'Outcome rates by student group; groups under 10 suppressed'
AS SELECT * FROM mart.equity_outcomes;

CREATE OR REPLACE SECURE VIEW support.risk_scores
    COMMENT = 'Early-warning scores; each support role sees its own modules only'
AS
SELECT
    r.code_module,
    r.code_presentation,
    r.id_student,
    r.risk,
    r.flagged,
    r.model_version,
    r.scored_at
FROM scoring.risk_scores AS r;

GRANT SELECT ON VIEW analytics.student_outcomes     TO ROLE {{analyst_role}};
GRANT SELECT ON VIEW analytics.presentation_summary TO ROLE {{analyst_role}};
GRANT SELECT ON VIEW analytics.equity_outcomes      TO ROLE {{analyst_role}};
GRANT SELECT ON VIEW support.risk_scores            TO ROLE {{support_role}};
