"""Milestone 3 tests: dynamic variables, synthetic data, per-row expected results, components, suites."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.models import (
    AssertionSpec,
    AssertionType,
    ExecutionReport,
    ExecutionStatus,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from services.components.service import ComponentService
from services.datasets.service import DatasetService
from services.datasets.variables import SyntheticDataGenerator, VariableScopeStore
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService
from ui.screens.test_management import DatasetEditorDialog


def test_synthetic_data_and_variable_scopes() -> None:
    g1 = SyntheticDataGenerator(seed=42)
    g2 = SyntheticDataGenerator(seed=42)
    assert g1.email() == g2.email()
    assert g1.phone() == g2.phone()

    scopes = VariableScopeStore()
    scopes.project["ENV_URL"] = "http://proj"
    scopes.environment["ENV_URL"] = "http://env"
    scopes.suite["USER"] = "suite_user"
    scopes.runtime["USER"] = "runtime_user"
    rendered = scopes.render("{{ENV_URL}}/{{USER}}")
    assert rendered == "http://env/runtime_user"


def test_dataset_enabled_rows_masking_and_editor(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    db = DatabaseManager(db_path=tmp_path / "ds.db")
    ds_svc = DatasetService(db)
    ds = ds_svc.save_dataset(
        "auth_rows",
        "json",
        [
            {"TEST_USERNAME": "demo", "TEST_PASSWORD": "secret", "EXPECTED_RESULT": "Welcome", "__enabled": True},
            {"TEST_USERNAME": "skip", "TEST_PASSWORD": "x", "EXPECTED_RESULT": "No", "__enabled": False},
        ],
    )
    assert len(ds_svc.get_rows(ds, enabled_only=True)) == 1
    assert ds_svc.extract_row_expected(ds_svc.get_rows(ds)[0]) == ["Welcome"]
    masked = ds_svc.mask_sensitive_row(ds_svc.get_rows(ds)[0])
    assert masked["TEST_PASSWORD"] == "***"

    dlg = DatasetEditorDialog(ds, ds_svc)
    try:
        assert dlg.table.rowCount() == 2
        dlg._add_row()
        assert dlg.table.rowCount() == 3
        dlg._save()
    finally:
        dlg.close()

    reloaded = ds_svc.list_datasets()[0]
    assert len(ds_svc.get_rows(reloaded)) == 3


def test_reusable_components_and_dependency_tracking(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "comp.db")
    comp_svc = ComponentService(db)
    s1 = RecordedStep(step_id="orig1", index=1, action="fill", value="{{USER}}")
    a1 = AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="{{MSG}}", step_id="orig1")
    comp = comp_svc.save_component("LoginFlow", [s1], [a1], parameters=["USER", "MSG"])
    assert comp.version == 1

    steps, asserts = comp_svc.instantiate(comp, param_overrides={"USER": "demo", "MSG": "Welcome"})
    assert steps[0].value == "demo"
    assert steps[0].step_id != "orig1"
    assert asserts[0].step_id == steps[0].step_id
    assert asserts[0].expected_value == "Welcome"

    tc = TestCaseService(db).create(name="Uses Login", instruction="Login", expected_results="Welcome")
    RecordingService(db).save(tc.id, Recording(base_url="http://localhost", steps=steps, assertions=asserts))
    affected = comp_svc.find_affected_test_cases("LoginFlow")
    assert len(affected) == 1
    assert affected[0].id == tc.id


def test_suite_failed_only_rerun_and_per_row_expected_hms(tmp_path: Path) -> None:
    server = HMSDemoServer()
    base = server.start()
    db = DatabaseManager(db_path=tmp_path / "suite.db")
    tc_svc = TestCaseService(db)
    rec_svc = RecordingService(db)
    suite_svc = TestSuiteService(db)

    tc_pass = tc_svc.create(name="PassCase", instruction="Login", expected_results="Welcome to HMS Dashboard", url=f"{base}/login", module="Auth", priority="High", tags="smoke")
    tc_fail = tc_svc.create(name="FailCase", instruction="Login", expected_results="Missing Text", url=f"{base}/login", module="Auth", priority="Low", tags="reg")
    login_steps = [
        RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="css", value='input[name="username"]')], value="{{TEST_USERNAME}}"),
        RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="css", value='input[name="password"]')], value="{{TEST_PASSWORD}}"),
        RecordedStep(index=3, action="click", locators=[RecordedLocator(strategy="css", value='button[type="submit"]')]),
    ]
    rec_svc.save(tc_pass.id, Recording(base_url=f"{base}/login", steps=login_steps))
    rec_svc.save(tc_fail.id, Recording(base_url=f"{base}/login", steps=login_steps))

    suite = suite_svc.create_suite("SmokeAndReg", [tc_pass.id, tc_fail.id], suite_type="Regression")
    assert len(suite_svc.filter_cases(suite.id, priority="High")) == 1
    dup = suite_svc.duplicate_suite(suite.id)
    assert dup.name.endswith("(Copy)")

    # Record a PASS for tc_pass and a FAIL for tc_fail
    db.save_execution_report(ExecutionReport(run_id="r_p", objective="p", url=base, status=ExecutionStatus.PASS, mode="replay", started_at="2026-12-05T10:00:00"), test_case_id=tc_pass.id, suite_id=suite.id)
    db.save_execution_report(ExecutionReport(run_id="r_f", objective="f", url=base, status=ExecutionStatus.FAIL, mode="replay", started_at="2026-12-05T10:01:00"), test_case_id=tc_fail.id, suite_id=suite.id)
    assert suite_svc.get_failed_case_ids(suite.id) == [tc_fail.id]

    settings = AppSettings()
    settings.execution.headless = True
    orch = AgentOrchestrator(settings=settings)
    try:
        # Run failed_only=True with per-row expected results (both valid and invalid login rows PASS!)
        rows = [
            {"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123", "EXPECTED_RESULT": "Welcome to HMS Dashboard"},
            {"TEST_USERNAME": "demo", "TEST_PASSWORD": "wrong", "EXPECTED_RESULT": "Invalid credentials"},
        ]
        reports = suite_svc.run_suite(
            suite.id,
            orch,
            dataset_rows=rows,
            mode="replay",
            failed_only=True,
        )
        assert len(reports) == 2
        assert all(r.status == ExecutionStatus.PASS for r in reports)
    finally:
        server.stop()
