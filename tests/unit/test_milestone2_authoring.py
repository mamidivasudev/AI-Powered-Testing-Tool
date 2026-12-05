"""Milestone 2 unit tests: No-Code Step Builder, Keyword/BDD parser, ElementPicker, Manual Execution."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from core.models import ExecutionStatus, RecordedStep, Recording
from core.observation.element_picker import build_picked_element
from database.repositories.db import DatabaseManager
from services.recordings.service import RecordingService
from services.test_cases.keyword_parser import (
    import_test_cases_from_file,
    parse_bdd_text,
    parse_keyword_script,
)
from services.test_cases.service import TestCaseService
from ui.screens.test_management import ManualTestExecutionDialog, ViewStepsDialog


def test_keyword_script_and_bdd_parser() -> None:
    script = """
    OPEN_URL | http://127.0.0.1:8000/login
    FILL | input[name="username"] | {{TEST_USERNAME}}
    CLICK | button[type="submit"]
    ASSERT | Welcome to HMS Dashboard
    """
    rec, exp = parse_keyword_script(script)
    assert rec.source == "keyword"
    assert len(rec.steps) == 3
    assert rec.steps[0].action == "navigate"
    assert rec.steps[1].action == "fill"
    assert rec.steps[2].action == "click"
    assert len(rec.assertions) == 1
    assert rec.assertions[0].step_id == rec.steps[2].step_id
    assert exp == ["Welcome to HMS Dashboard"]

    bdd = """
    Given user is on login page
    When user enters valid credentials
    Then should see "Welcome to HMS Dashboard"
    """
    inst, bdd_exp = parse_bdd_text(bdd)
    assert "Given user is on login page" in inst
    assert bdd_exp == "Welcome to HMS Dashboard"


def test_import_test_cases_csv(tmp_path: Path) -> None:
    csv_file = tmp_path / "cases.csv"
    csv_file.write_text("name,url,instruction,expected_results\nLogin,http://localhost/login,Do login,Welcome\n", encoding="utf-8")
    rows = import_test_cases_from_file(csv_file)
    assert len(rows) == 1
    assert rows[0]["name"] == "Login"


def test_build_picked_element_generates_ranked_locators_and_xpath() -> None:
    picked = build_picked_element(
        {
            "tag": "button",
            "role": "button",
            "accessible_name": "Sign In",
            "text": "Sign In",
            "attributes": {"data-testid": "login-btn", "id": "submit-btn"},
            "css_path": "#submit-btn",
            "xpath": "//*[@id='submit-btn']",
            "frame_url": "http://localhost/login",
        }
    )
    assert picked.locators[0].strategy == "testid"
    assert any("xpath=" in loc.value for loc in picked.locators)
    assert picked.fingerprint["accessible_name"] == "Sign In"


def test_test_case_lifecycle_and_manual_execution_dialog(tmp_path: Path, monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    monkeypatch.setattr("ui.screens.test_management.REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr("ui.screens.test_management.QMessageBox.information", lambda *a, **k: None)

    db = DatabaseManager(db_path=tmp_path / "m2.db")
    svc = TestCaseService(db)
    tc = svc.create(
        name="Manual Login",
        instruction="Open login\nSubmit valid credentials",
        expected_results="Welcome to HMS Dashboard",
        url="http://localhost/login",
        submodule="Auth",
        test_type="Smoke",
        lifecycle_status="Approved",
        execution_mode="manual",
    )
    assert tc.lifecycle_status == "Approved"
    assert tc.execution_mode == "manual"

    # Test Step Builder (toggle enable + duplicate step)
    rec = RecordingService(db).save(
        tc.id,
        Recording(
            base_url=tc.url,
            source="builder",
            steps=[RecordedStep(index=1, action="navigate", value="http://localhost/login", source="builder")],
        ),
        make_active=True,
    )
    vs = ViewStepsDialog(rec, RecordingService(db))
    try:
        vs.table.selectRow(0)
        vs._dup_step()
        assert len(vs.rec.steps) == 2
        vs.table.selectRow(1)
        vs._toggle_step()
        assert vs.rec.steps[1].enabled is False
        vs._save()
    finally:
        vs.close()

    # Test Manual Execution Mode
    mdlg = ManualTestExecutionDialog(tc, db, recording=RecordingService(db).get_active(tc.id))
    try:
        assert mdlg.table.rowCount() == 1  # disabled step is skipped
        mdlg.table.cellWidget(0, 5).setCurrentText("PASS")  # type: ignore[union-attr]
        mdlg._complete_run()
    finally:
        mdlg.close()

    runs = db.list_runs()
    assert len(runs) == 1
    assert runs[0].mode == "manual"
    assert runs[0].status == ExecutionStatus.PASS.value
