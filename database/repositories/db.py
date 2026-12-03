"""SQLite engine, session factory, and execution persistence helpers."""

from __future__ import annotations

from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import STORAGE_DIR
from core.models import ExecutionReport
from database.models.entities import (
    AssertionResultRow,
    AuditLogRow,
    Base,
    ExecutionRunRow,
    ExecutionStepRow,
    SafetyEventRow,
)


class DatabaseManager:
    """Manages SQLite connections and schema initialization."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (STORAGE_DIR / "recordonce.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{self.db_path}", future=True)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)

    def session(self) -> Session:
        return self.SessionLocal()

    def save_execution_report(
        self,
        report: ExecutionReport,
        project_name: str = "Hospital Management",
        environment_name: str = "Local",
        test_case_id: int | None = None,
        suite_id: int | None = None,
        report_json_path: str = "",
    ) -> None:
        with self.session() as db:
            db.add(
                ExecutionRunRow(
                    run_id=report.run_id,
                    project_name=project_name,
                    environment_name=environment_name,
                    test_case_id=test_case_id,
                    suite_id=suite_id,
                    objective=report.objective,
                    url=report.url,
                    status=report.status.value,
                    duration_seconds=report.duration_seconds,
                    total_actions=report.total_actions,
                    ai_request_count=report.ai_request_count,
                    summary=report.summary,
                    report_json_path=report_json_path,
                    started_at=report.started_at,
                    ended_at=report.ended_at,
                )
            )
            for s in report.steps:
                db.add(
                    ExecutionStepRow(
                        run_id=report.run_id,
                        step_number=s.step_number,
                        tool_name=s.tool_name,
                        status=s.status,
                        result_summary=s.result_summary,
                    )
                )
            for a in report.assertions:
                db.add(
                    AssertionResultRow(
                        run_id=report.run_id,
                        assertion_id=a.assertion_id,
                        passed=a.passed,
                        expected_value=a.expected_value,
                        actual_value=a.actual_value[:500],
                    )
                )
            for ev in report.safety_events:
                db.add(SafetyEventRow(run_id=report.run_id, message=ev))
            db.add(AuditLogRow(actor="orchestrator", action="execution_completed", details=f"{report.run_id}: {report.status.value}"))
            db.commit()

    def list_runs(self, limit: int = 50) -> list[ExecutionRunRow]:
        with self.session() as db:
            return (
                db.query(ExecutionRunRow)
                .order_by(ExecutionRunRow.id.desc())
                .limit(limit)
                .all()
            )
