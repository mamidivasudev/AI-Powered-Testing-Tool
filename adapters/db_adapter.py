"""Read-only-by-default Database Validation Adapter (Milestone 7)."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import create_engine, text

from core.models import AssertionOutcome

_SELECT_ONLY_RE = re.compile(r"^\s*SELECT\b", re.IGNORECASE)
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|ATTACH|PRAGMA)\b",
    re.IGNORECASE,
)


class DBValidationAdapter:
    """Executes parameterized read-only SELECT queries to validate DB state."""

    def __init__(self, connection_url: str, allow_write: bool = False) -> None:
        self.connection_url = connection_url
        self.allow_write = allow_write
        self.engine = create_engine(connection_url, future=True)

    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        if not self.allow_write:
            if not _SELECT_ONLY_RE.match(sql) or _FORBIDDEN_SQL_RE.search(sql):
                raise ValueError("BLOCKED: Only read-only SELECT queries are allowed by default.")
        with self.engine.connect() as conn:
            res = conn.execute(text(sql), params or {})
            return [dict(r._mapping) for r in res]

    def assert_record_exists(
        self,
        sql: str,
        params: dict[str, Any] | None = None,
        expected_min_count: int = 1,
        assertion_id: str = "DB_EXISTS",
    ) -> AssertionOutcome:
        try:
            rows = self.query(sql, params)
            passed = len(rows) >= expected_min_count
            return AssertionOutcome(
                assertion_id=assertion_id,
                passed=passed,
                expected_value=f">= {expected_min_count} row(s)",
                actual_value=f"{len(rows)} row(s)",
                evidence=f"Executed parameterized query",
            )
        except Exception as exc:  # noqa: BLE001
            return AssertionOutcome(
                assertion_id=assertion_id,
                passed=False,
                expected_value=f">= {expected_min_count} row(s)",
                actual_value="ERROR",
                evidence=str(exc),
            )

    def assert_field_equals(
        self,
        sql: str,
        field_name: str,
        expected_value: Any,
        params: dict[str, Any] | None = None,
        assertion_id: str = "DB_FIELD",
    ) -> AssertionOutcome:
        try:
            rows = self.query(sql, params)
            actual = rows[0].get(field_name) if rows else None
            return AssertionOutcome(
                assertion_id=assertion_id,
                passed=(bool(rows) and actual == expected_value),
                expected_value=str(expected_value),
                actual_value=str(actual),
                evidence=f"Field '{field_name}' from query",
            )
        except Exception as exc:  # noqa: BLE001
            return AssertionOutcome(
                assertion_id=assertion_id,
                passed=False,
                expected_value=str(expected_value),
                actual_value="ERROR",
                evidence=str(exc),
            )
