"""Snowflake-only SQL: every template renders and every statement parses."""

from __future__ import annotations

import logging

import pytest
import sqlglot

from sfplatform import sqlrunner
from sfplatform.config import Settings
from sfplatform.sf import statements

FOLDERS = ["setup", "load", "transform", "govern"]

# Valid Snowflake DDL that the sqlglot parser does not yet understand.
NOT_PARSED = ("CREATE ROW ACCESS POLICY",)


@pytest.mark.parametrize("folder", FOLDERS)
def test_templates_render_completely(folder):
    for name, sql in sqlrunner.read(folder, Settings().template_vars()):
        assert "{{" not in sql, name


def test_missing_template_value_is_an_error():
    with pytest.raises(KeyError):
        sqlrunner.render("SELECT {{nothing}}", {})


logging.getLogger("sqlglot").setLevel(logging.ERROR)  # Snowflake-only DDL falls back quietly


@pytest.mark.parametrize("folder", FOLDERS)
def test_statements_parse_as_snowflake(folder):
    for _name, sql in sqlrunner.read(folder, Settings().template_vars()):
        for stmt in statements(sql):
            body = "\n".join(
                ln for ln in stmt.splitlines() if not ln.strip().startswith("--")
            ).strip()
            if not body or body.upper().startswith(NOT_PARSED):
                continue
            sqlglot.parse_one(body, read="snowflake")  # raises on a syntax error


def test_roles_are_separated():
    setup = "".join(sql for _, sql in sqlrunner.read("setup", Settings().template_vars()))
    s = Settings()
    assert f"APPLY MASKING POLICY ON ACCOUNT TO ROLE {s.governor_role}" in setup
    assert f"APPLY MASKING POLICY ON ACCOUNT TO ROLE {s.engineer_role}" not in setup
    assert "RESOURCE MONITOR" in setup and "AUTO_SUSPEND = 60" in setup
