"""Application build and release management with cross-build comparison (Milestone 5)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from database.models.entities import BuildRow, ExecutionRunRow
from database.repositories.db import DatabaseManager


class BuildService:
    """Register application builds and compare test execution results across builds."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def register_build(
        self,
        build_number: str,
        app_version: str = "",
        release_name: str = "",
        project_name: str = "Hospital Management",
        environment_name: str = "Local",
        release_notes: str = "",
        previous_build_id: int | None = None,
    ) -> BuildRow:
        with self.db.session() as db:
            row = BuildRow(
                project_name=project_name,
                build_number=build_number.strip(),
                app_version=app_version.strip(),
                release_name=release_name.strip(),
                environment_name=environment_name,
                deployment_date=datetime.now().strftime("%Y-%m-%d"),
                release_notes=release_notes.strip(),
                previous_build_id=previous_build_id,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return row

    def list_builds(self, project_name: str | None = None) -> list[BuildRow]:
        with self.db.session() as db:
            q = db.query(BuildRow)
            if project_name:
                q = q.filter(BuildRow.project_name == project_name)
            return q.order_by(BuildRow.id.desc()).all()

    def compare_builds(self, prev_build: str, curr_build: str) -> dict[str, list[dict[str, Any]]]:
        """Compare test_case_id statuses between two build numbers (fixed vs regressed vs stable)."""
        with self.db.session() as db:
            prev_runs = db.query(ExecutionRunRow).filter(ExecutionRunRow.build_number == prev_build).all()
            curr_runs = db.query(ExecutionRunRow).filter(ExecutionRunRow.build_number == curr_build).all()

        prev_by_tc = {r.test_case_id: r.status for r in prev_runs if r.test_case_id is not None}
        curr_by_tc = {r.test_case_id: r.status for r in curr_runs if r.test_case_id is not None}

        fixed: list[dict[str, Any]] = []
        regressed: list[dict[str, Any]] = []
        persisting: list[dict[str, Any]] = []
        stable: list[dict[str, Any]] = []

        for tc_id, cs in curr_by_tc.items():
            ps = prev_by_tc.get(tc_id)
            item = {"test_case_id": tc_id, "prev_status": ps or "NOT RUN", "curr_status": cs}
            if ps in ("FAIL", "ERROR") and cs == "PASS":
                fixed.append(item)
            elif ps == "PASS" and cs in ("FAIL", "ERROR"):
                regressed.append(item)
            elif ps in ("FAIL", "ERROR") and cs in ("FAIL", "ERROR"):
                persisting.append(item)
            elif ps == "PASS" and cs == "PASS":
                stable.append(item)

        return {"fixed": fixed, "regressed": regressed, "persisting": persisting, "stable": stable}
