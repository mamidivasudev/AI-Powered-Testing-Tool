"""Granular Master Reset service with PIN verification (default PIN: 1851421)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterable

from config.settings import REPORTS_DIR, SCREENSHOTS_DIR, STORAGE_DIR, TRACES_DIR
from database.models.entities import (
    AssertionResultRow,
    AuditLogRow,
    BuildRow,
    CredentialRefRow,
    DefectHistoryRow,
    DefectRow,
    EnvironmentRow,
    ExecutionRunRow,
    ExecutionStepRow,
    ProjectRow,
    RecordingRow,
    RequirementRow,
    RequirementTestCaseRow,
    ReusableComponentRow,
    SafetyEventRow,
    ScheduleRow,
    SuiteTestCaseRow,
    TestCaseRow,
    TestCaseVersionRow,
    TestDatasetRow,
    TestSuiteRow,
)
from database.repositories.db import DatabaseManager
from services.projects.store import ProjectStore

MASTER_RESET_PIN = "1851421"

RESET_CATEGORIES: list[tuple[str, str]] = [
    ("executions", "Execution History, Reports, Screenshots && Traces"),
    ("test_cases", "Test Cases, Recordings && Reusable Components"),
    ("test_suites", "Test Suites && Scheduled Runs"),
    ("datasets", "Test Datasets (CSV / Excel / JSON)"),
    ("quality", "Builds, Requirements, RTM && Defects"),
    ("projects", "Projects && Environments (resets to default project)"),
    ("sessions", "Saved Browser Sessions && Credential References"),
]


def _clear_dir(path: Path) -> int:
    if not path.exists():
        return 0
    count = 0
    for item in path.iterdir():
        try:
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
            count += 1
        except OSError:
            continue
    return count


class MasterResetService:
    """Selectively resets RecordOnce AI runtime data after PIN confirmation."""

    def __init__(self, db: DatabaseManager, storage_dir: Path | None = None) -> None:
        self.db = db
        self.storage_dir = storage_dir or STORAGE_DIR

    @staticmethod
    def verify_pin(pin: str) -> bool:
        return pin.strip() == MASTER_RESET_PIN

    def reset(self, categories: Iterable[str], pin: str = "", require_pin: bool = True) -> dict[str, int]:
        if require_pin and not self.verify_pin(pin):
            raise ValueError("Invalid Master Reset PIN.")

        selected = set(categories)
        summary: dict[str, int] = {}

        with self.db.session() as s:
            if "executions" in selected:
                deleted = 0
                for model in (AssertionResultRow, ExecutionStepRow, SafetyEventRow, AuditLogRow, ExecutionRunRow):
                    deleted += s.query(model).delete()
                files_del = (
                    _clear_dir(REPORTS_DIR if self.storage_dir == STORAGE_DIR else self.storage_dir / "reports")
                    + _clear_dir(SCREENSHOTS_DIR if self.storage_dir == STORAGE_DIR else self.storage_dir / "screenshots")
                    + _clear_dir(TRACES_DIR if self.storage_dir == STORAGE_DIR else self.storage_dir / "traces")
                    + _clear_dir(self.storage_dir / "baselines")
                )
                summary["executions"] = deleted + files_del

            if "test_cases" in selected:
                deleted = 0
                for model in (RequirementTestCaseRow, SuiteTestCaseRow, RecordingRow, TestCaseVersionRow, ReusableComponentRow, TestCaseRow):
                    deleted += s.query(model).delete()
                summary["test_cases"] = deleted

            if "test_suites" in selected:
                deleted = 0
                for model in (ScheduleRow, SuiteTestCaseRow, TestSuiteRow):
                    deleted += s.query(model).delete()
                summary["test_suites"] = deleted

            if "datasets" in selected:
                summary["datasets"] = s.query(TestDatasetRow).delete()

            if "quality" in selected:
                deleted = 0
                for model in (DefectHistoryRow, DefectRow, RequirementTestCaseRow, RequirementRow, BuildRow):
                    deleted += s.query(model).delete()
                summary["quality"] = deleted

            if "projects" in selected:
                deleted = s.query(EnvironmentRow).delete() + s.query(ProjectRow).delete()
                proj_file = self.storage_dir / "projects.json"
                if proj_file.exists():
                    proj_file.unlink(missing_ok=True)
                    deleted += 1
                ProjectStore(path=proj_file).load()
                summary["projects"] = deleted

            if "sessions" in selected:
                deleted = s.query(CredentialRefRow).delete()
                deleted += _clear_dir(self.storage_dir / "sessions")
                summary["sessions"] = deleted

            s.commit()

        return summary
