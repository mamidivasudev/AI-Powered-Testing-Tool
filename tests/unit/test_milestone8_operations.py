"""Milestone 8 tests: Headless CLI, ScheduleService, BackupService, IssueTracker adapters."""

from __future__ import annotations

from pathlib import Path

from cli import main as cli_main
from core.models import RecordedLocator, RecordedStep, Recording
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from integrations.trackers import GitHubIssuesAdapter, JiraAdapter
from services.backup.service import BackupService
from services.recordings.service import RecordingService
from services.scheduler.service import ScheduleService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService


def test_schedule_and_backup_restore(tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    storage.mkdir()
    db = DatabaseManager(db_path=storage / "recordonce.db")
    tc = TestCaseService(db).create(name="SchedCase", instruction="Open", expected_results="OK")
    suite = TestSuiteService(db).create_suite("DailySmoke", [tc.id])

    sched_svc = ScheduleService(db)
    sched = sched_svc.create_schedule("Nightly", suite.id, cadence="daily")
    assert sched.enabled is True
    updated = sched_svc.mark_executed(sched.id, "PASS")
    assert updated.last_status == "PASS"

    (storage / "projects.json").write_text("[]", encoding="utf-8")
    bk = BackupService(storage_dir=storage)
    zip_path = bk.export_backup(tmp_path / "backup.zip")
    assert zip_path.exists()

    restore_dir = tmp_path / "restored"
    restored = BackupService(storage_dir=restore_dir).restore_backup(zip_path)
    assert "recordonce.db" in restored
    assert "projects.json" in restored


def test_headless_cli_runs_case_and_writes_junit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RECORDONCE_STORAGE_DIR", str(tmp_path))
    import config.settings as cs
    import database.repositories.db as dbr
    import reporting.exporters.exporter as rexp

    monkeypatch.setattr(cs, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(cs, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(cs, "SCREENSHOTS_DIR", tmp_path / "screenshots")
    monkeypatch.setattr(cs, "TRACES_DIR", tmp_path / "traces")
    monkeypatch.setattr(dbr, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(dbr, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(rexp, "REPORTS_DIR", tmp_path / "reports")

    server = HMSDemoServer()
    base = server.start()
    db = DatabaseManager(db_path=tmp_path / "recordonce.db")
    tc = TestCaseService(db).create(
        name="CLI Login",
        instruction="Login",
        expected_results="Welcome to HMS Dashboard",
        url=f"{base}/login",
    )
    RecordingService(db).save(
        tc.id,
        Recording(
            base_url=f"{base}/login",
            steps=[
                RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="css", value='input[name="username"]')], value="demo"),
                RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="css", value='input[name="password"]')], value="demo123"),
                RecordedStep(index=3, action="click", locators=[RecordedLocator(strategy="css", value='button[type="submit"]')]),
            ],
        ),
    )
    try:
        rc = cli_main(["run-case", "--case-id", str(tc.id), "--mode", "replay", "--headless", "--junit"])
        assert rc == 0
        assert any((tmp_path / "reports").glob("junit_*.xml"))
    finally:
        server.stop()


def test_tracker_adapters_init() -> None:
    gh = GitHubIssuesAdapter("org/repo", "tok")
    jr = JiraAdapter("https://example.atlassian.net", "qa@example.com", "tok", "QA")
    assert gh.repo == "org/repo"
    assert jr.project_key == "QA"
