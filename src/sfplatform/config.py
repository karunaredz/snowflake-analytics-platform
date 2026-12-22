"""Names, paths and settings used across the platform.

Everything that differs between accounts can be changed with an environment
variable, so the same code runs on a trial account or a production one.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_DIR = Path(__file__).parent
SQL_DIR = PACKAGE_DIR / "sql"

# The CSV files of the Open University Learning Analytics Dataset.
# raw table name -> file name
RAW_FILES = {
    "courses": "courses.csv",
    "assessments": "assessments.csv",
    "vle": "vle.csv",
    "student_info": "studentInfo.csv",
    "student_registration": "studentRegistration.csv",
    "student_assessment": "studentAssessment.csv",
    "student_vle": "studentVle.csv",
}

# Tables compared row for row between Snowflake and the DuckDB reference.
# table -> key columns
RECONCILED_TABLES = {
    "mart.student_outcomes": ["code_module", "code_presentation", "id_student"],
    "mart.presentation_summary": ["code_module", "code_presentation"],
    "mart.weekly_engagement": ["code_module", "code_presentation", "final_result", "week"],
    "mart.equity_outcomes": ["dimension", "group"],
    "scoring.features": ["code_module", "code_presentation", "id_student"],
}


@dataclass(frozen=True)
class Settings:
    """Account objects created and used by the platform."""

    connection: str = field(default_factory=lambda: os.environ.get("SFP_CONNECTION", "learning"))
    database: str = field(
        default_factory=lambda: os.environ.get("SFP_DATABASE", "LEARNING_ANALYTICS")
    )
    warehouse: str = field(default_factory=lambda: os.environ.get("SFP_WAREHOUSE", "LA_WH"))
    monitor: str = "LA_MONITOR"
    credit_quota: int = field(default_factory=lambda: int(os.environ.get("SFP_CREDIT_QUOTA", "10")))
    cutoff: int = 28  # prediction day for the early-warning features
    admin_role: str = "ACCOUNTADMIN"
    engineer_role: str = "LA_ENGINEER"
    governor_role: str = "LA_GOVERNOR"
    analyst_role: str = "LA_ANALYST"
    support_role: str = "LA_SUPPORT"
    # Modules the support role may see in the risk scores (a demo assignment).
    support_modules: tuple[str, ...] = ("AAA", "BBB")
    # Price used only to turn credits into dollars in the cost report.
    usd_per_credit: float = field(
        default_factory=lambda: float(os.environ.get("SFP_USD_PER_CREDIT", "3.0"))
    )

    def template_vars(self) -> dict[str, str]:
        return {
            "database": self.database,
            "warehouse": self.warehouse,
            "monitor": self.monitor,
            "credit_quota": str(self.credit_quota),
            "cutoff": str(self.cutoff),
            "engineer_role": self.engineer_role,
            "governor_role": self.governor_role,
            "analyst_role": self.analyst_role,
            "support_role": self.support_role,
            "support_modules": ", ".join(
                f"('{self.support_role}', '{m}')" for m in self.support_modules
            ),
        }


@dataclass(frozen=True)
class Paths:
    """Local files: input data, reports and the DuckDB reference warehouse."""

    root: Path

    @property
    def data_dir(self) -> Path:
        default = self.root.parent / "learning-analytics-pipeline" / "data" / "raw" / "oulad"
        return Path(os.environ.get("SFP_DATA_DIR", default))

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    @property
    def reference(self) -> Path:
        return self.root / "data" / "reference.duckdb"

    @property
    def model_dir(self) -> Path:
        default = self.root.parent / "student-retention-model" / "models"
        return Path(os.environ.get("SFP_MODEL_DIR", default))
