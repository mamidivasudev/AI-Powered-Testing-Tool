"""Milestone 5 tests: Builds & cross-build regression, Requirements & RTM, Defects & Retesting."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.models import (
    AssertionOutcome,
    ExecutionReport,
    ExecutionStatus,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from services.defects.service import DefectService
from services.recordings.service import RecordingService
from services.releases.service import BuildService
from services.requirements.service import RequirementService
from services.test_cases.service import TestCaseService
from ui.screens.quality import BuildsDialog, DefectsDialog, RequirementsRTMDialog


def test_build_comparison_detects_fixed_and_regressed(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "b.db")
    bs = BuildService(db)
    bs.register_build("1.0.1", app_version="1.0", release_name="Sprint 1")
    bs.register_build("1.0.2", app_version="1.0", release_name="Sprint 2")

    db.save_execution_report(ExecutionReport(run_id="r1", objective="Login", url="http://x", status=ExecutionStatus.FAIL, build_version="1.0.1", started_at="2026-12-05T10:00:00"), test_case_id=1)
    db.save_execution_report(ExecutionReport(run_id="r2", objective="Login", url="http://x", status=ExecutionStatus.PASS, build_version="1.0.2", started_at="2026-12-05T11:00:00"), test_case_id=1)

    db.save_execution_report(ExecutionReport(run_id="r3", objective="Reg", url="http://x", status=ExecutionStatus.PASS, build_version="1.0.1", started_at="2026-12-05T10:00:00"), test_case_id=2)
    db.save_execution_report(ExecutionReport(run_id="r4", objective="Reg", url="http://x", status=ExecutionStatus.FAIL, build_version="1.0.2", started_at="2026-12-05T11:00:00"), test_case_id=2)

    cmp = bs.compare_builds("1.0.1", "1.0.2")
    assert len(cmp["fixed"]) == 1 and cmp["fixed"][0]["test_case_id"] == 1
    assert len(cmp["regressed"]) == 1 and cmp["regressed"][0]["test_case_id"] == 2


def test_requirements_import_and_rtm(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "req.db")
    req_svc = RequirementService(db)
    tc_svc = TestCaseService(db)

    md = tmp_path / "reqs.md"
    md.write_text("- User must be able to login with valid credentials\n- Dashboard must load\n", encoding="utf-8")
    imported = req_svc.import_from_file(md)
    assert len(imported) == 2

    tc = tc_svc.create(name="Login Test", instruction="Login", expected_results="Welcome")
    req_svc.link_test_case(imported[0].id, tc.id)
    db.save_execution_report(ExecutionReport(run_id="r_ok", objective="Login", url="http://x", status=ExecutionStatus.PASS, started_at="2026-12-05T10:00:00"), test_case_id=tc.id)

    rtm = req_svc.build_rtm()
    by_id = {row["requirement_id"]: row for row in rtm}
    assert by_id[imported[0].id]["coverage_status"] == "Covered & Passed"
    assert by_id[imported[1].id]["coverage_status"] == "Uncovered"


def test_defect_lifecycle_retest_and_dialogs(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])

    server = HMSDemoServer()
    base = server.start()
    db = DatabaseManager(db_path=tmp_path / "def.db")
    tc_svc = TestCaseService(db)
    rec_svc = RecordingService(db)
    def_svc = DefectService(db)

    tc = tc_svc.create(name="Login Defect Case", instruction="Login", expected_results="Welcome to HMS Dashboard", url=f"{base}/login")
    rec_svc.save(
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

    failed_rep = ExecutionReport(
        run_id="r_fail",
        test_case_id=tc.id,
        objective="Login",
        url=f"{base}/login",
        status=ExecutionStatus.FAIL,
        build_version="1.0.1",
        started_at="2026-12-05T10:00:00",
        assertions=[AssertionOutcome(assertion_id="A1", passed=False, expected_value="Welcome", actual_value="Error")],
        summary="Failed on 1.0.1",
    )
    defect = def_svc.create_from_report(failed_rep)
    def_svc.transition_status(defect.id, "Ready for Retest", comment="Fixed in 1.0.2")
    assert len(def_svc.get_history(defect.id)) == 2

    settings = AppSettings()
    settings.execution.headless = True
    try:
        res = def_svc.retest_defect(defect.id, AgentOrchestrator(settings=settings), new_build_number="1.0.2", mode="replay")
        assert res["new_status"] == "PASS"
        assert res["recommendation"] == "Closed"
    finally:
        server.stop()

    for dlg in (BuildsDialog(db), RequirementsRTMDialog(db), DefectsDialog(db)):
        dlg.close()
