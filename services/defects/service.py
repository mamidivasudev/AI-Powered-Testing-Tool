"""Integrated Defect Lifecycle and Retesting Workflow (Milestone 5)."""

from __future__ import annotations

import json
from typing import Any, Literal
from uuid import uuid4

from core.agent.orchestrator import AgentOrchestrator
from core.agent.runner import run_test_case
from core.models import ExecutionReport, ExecutionStatus
from database.models.entities import DefectHistoryRow, DefectRow, TestCaseRow, utcnow
from database.repositories.db import DatabaseManager

DEFECT_STATUSES = [
    "New",
    "Open",
    "Assigned",
    "In Progress",
    "Fixed",
    "Ready for Retest",
    "Retesting",
    "Reopened",
    "Closed",
    "Deferred",
    "Rejected",
    "Duplicate",
]


class DefectService:
    """Create, track, transition, and retest software defects linked to runs & test cases."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create(
        self,
        title: str,
        description: str = "",
        project_name: str = "Hospital Management",
        module: str = "General",
        build_number: str = "",
        environment_name: str = "Local",
        requirement_id: int | None = None,
        test_case_id: int | None = None,
        run_id: str = "",
        steps_to_reproduce: str = "",
        expected_result: str = "",
        actual_result: str = "",
        severity: str = "Major",
        priority: str = "Medium",
        assigned_developer: str = "",
        screenshots: list[str] | None = None,
        trace_path: str = "",
    ) -> DefectRow:
        code = f"DEF-{uuid4().hex[:6].upper()}"
        with self.db.session() as db:
            row = DefectRow(
                defect_code=code,
                title=title.strip(),
                description=description.strip(),
                project_name=project_name,
                module=module,
                build_number=build_number,
                environment_name=environment_name,
                requirement_id=requirement_id,
                test_case_id=test_case_id,
                run_id=run_id,
                steps_to_reproduce=steps_to_reproduce,
                expected_result=expected_result,
                actual_result=actual_result,
                severity=severity,
                priority=priority,
                assigned_developer=assigned_developer,
                status="New",
                screenshots_json=json.dumps(list(screenshots or [])),
                trace_path=trace_path,
            )
            db.add(row)
            db.flush()
            db.add(DefectHistoryRow(defect_id=row.id, old_status="", new_status="New", comment="Defect created"))
            db.commit()
            db.refresh(row)
            return row

    def create_from_report(self, report: ExecutionReport, title: str = "") -> DefectRow:
        """Create a pre-filled Defect from a failed ExecutionReport."""
        steps_txt = "\n".join(f"{s.step_number}. {s.tool_name}: {s.result_summary}" for s in report.steps)
        exp_txt = " | ".join(a.expected_value for a in report.assertions if not a.passed)
        act_txt = " | ".join(a.actual_value[:120] for a in report.assertions if not a.passed) or report.summary
        return self.create(
            title=title or f"[{report.status.value}] {report.objective[:80]}",
            description=report.summary,
            project_name=report.project_name or "Hospital Management",
            build_number=report.build_version,
            environment_name=report.environment_name or "Local",
            test_case_id=report.test_case_id,
            run_id=report.run_id,
            steps_to_reproduce=steps_txt,
            expected_result=exp_txt,
            actual_result=act_txt,
            screenshots=report.screenshots,
            trace_path=report.trace_path,
        )

    def list_all(self, project_name: str | None = None) -> list[DefectRow]:
        with self.db.session() as db:
            q = db.query(DefectRow)
            if project_name:
                q = q.filter(DefectRow.project_name == project_name)
            return q.order_by(DefectRow.id.desc()).all()

    def transition_status(
        self,
        defect_id: int,
        new_status: str,
        changed_by: str = "QA Tester",
        comment: str = "",
    ) -> DefectRow:
        with self.db.session() as db:
            row = db.get(DefectRow, defect_id)
            if row is None:
                raise ValueError(f"Defect {defect_id} not found")
            old = row.status
            row.status = new_status
            row.updated_at = utcnow()
            db.add(
                DefectHistoryRow(
                    defect_id=row.id,
                    old_status=old,
                    new_status=new_status,
                    changed_by=changed_by,
                    comment=comment,
                )
            )
            db.commit()
            db.refresh(row)
            return row

    def get_history(self, defect_id: int) -> list[DefectHistoryRow]:
        with self.db.session() as db:
            return (
                db.query(DefectHistoryRow)
                .filter_by(defect_id=defect_id)
                .order_by(DefectHistoryRow.id.asc())
                .all()
            )

    def retest_defect(
        self,
        defect_id: int,
        orchestrator: AgentOrchestrator,
        new_build_number: str = "",
        mode: Literal["auto", "ai", "replay"] = "auto",
        secrets: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Re-run the linked TestCase against a new build and recommend Closed or Reopened."""
        with self.db.session() as db:
            defect = db.get(DefectRow, defect_id)
            if defect is None:
                raise ValueError(f"Defect {defect_id} not found")
            if defect.test_case_id is None:
                raise ValueError("Defect has no linked test_case_id for automated retesting.")
            tc = db.get(TestCaseRow, defect.test_case_id)
            if tc is None:
                raise ValueError(f"Linked TestCase {defect.test_case_id} not found")

        self.transition_status(defect_id, "Retesting", comment=f"Retesting on build {new_build_number or 'current'}")
        rep = run_test_case(
            tc,
            mode=mode,
            db=self.db,
            settings=orchestrator.settings,
            orchestrator=orchestrator,
            secrets=secrets,
        )
        rep.build_version = new_build_number
        self.db.save_execution_report(
            rep,
            project_name=defect.project_name,
            environment_name=defect.environment_name,
            test_case_id=tc.id,
        )
        recommendation = "Closed" if rep.status == ExecutionStatus.PASS else "Reopened"
        return {
            "defect_id": defect_id,
            "new_run_id": rep.run_id,
            "new_status": rep.status.value,
            "recommendation": recommendation,
            "report": rep,
        }
