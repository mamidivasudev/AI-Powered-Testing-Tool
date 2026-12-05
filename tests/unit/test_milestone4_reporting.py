"""Milestone 4 tests: RunComparison, failure classification, CSV/JUnit XML exports, History gallery."""

from __future__ import annotations

import os
from pathlib import Path
from xml.etree import ElementTree as ET

from PySide6.QtWidgets import QApplication

from core.models import AssertionOutcome, ExecutionReport, ExecutionStatus
from reporting.comparison import classify_failure, compare_runs
from reporting.exporters.exporter import ReportExporter
from ui.screens.secondary import HistoryScreen


def test_failure_classification_and_run_comparison() -> None:
    prev = ExecutionReport(
        run_id="r1",
        objective="Login",
        url="http://localhost/login",
        status=ExecutionStatus.PASS,
        mode="replay",
        duration_seconds=2.0,
        started_at="2026-12-05T10:00:00",
        assertions=[AssertionOutcome(assertion_id="A1", passed=True, expected_value="Welcome", actual_value="Welcome")],
    )
    curr = ExecutionReport(
        run_id="r2",
        objective="Login",
        url="http://localhost/login",
        status=ExecutionStatus.FAIL,
        mode="replay",
        duration_seconds=3.5,
        started_at="2026-12-05T10:05:00",
        assertions=[AssertionOutcome(assertion_id="A1", passed=False, expected_value="Welcome", actual_value="500 Error")],
        console_errors=["Uncaught TypeError"],
        summary="Expected assertion failed",
    )
    assert classify_failure(curr) == "Application defect"
    cmp = compare_runs(prev, curr)
    assert "Potential regression" in cmp.classification
    assert len(cmp.newly_failed_assertions) == 1
    assert cmp.duration_delta_sec == 1.5
    assert cmp.new_console_errors == ["Uncaught TypeError"]


def test_csv_and_junit_xml_exports(tmp_path: Path) -> None:
    exp = ReportExporter(output_dir=tmp_path)
    r_pass = ExecutionReport(
        run_id="rp",
        project_name="HMS",
        test_case_name="Valid Login",
        objective="Valid Login",
        url="http://localhost/login",
        status=ExecutionStatus.PASS,
        mode="replay",
        duration_seconds=1.2,
        started_at="2026-12-05T10:00:00",
    )
    r_fail = ExecutionReport(
        run_id="rf",
        project_name="HMS",
        test_case_name="Bad Login",
        objective="Bad Login",
        url="http://localhost/login",
        status=ExecutionStatus.FAIL,
        mode="replay",
        duration_seconds=2.1,
        started_at="2026-12-05T10:01:00",
        assertions=[AssertionOutcome(assertion_id="A1", passed=False, expected_value="Welcome", actual_value="Denied")],
        summary="Assertion A1 failed",
    )

    csv_path = exp.export_csv(r_fail)
    assert csv_path.exists()
    assert "Bad Login" in csv_path.read_text(encoding="utf-8")

    xml_path = exp.export_junit_xml([r_pass, r_fail], suite_name="Smoke")
    assert xml_path.exists()
    root = ET.fromstring(xml_path.read_text(encoding="utf-8"))
    assert root.attrib["tests"] == "2"
    assert root.attrib["failures"] == "1"


def test_history_screen_screenshot_gallery(tmp_path: Path, monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    monkeypatch.setattr("ui.screens.secondary.REPORTS_DIR", tmp_path)

    rep = ExecutionReport(
        run_id="r_shot",
        objective="Shot check",
        url="http://localhost",
        status=ExecutionStatus.PASS,
        mode="replay",
        started_at="2026-12-05T10:00:00",
        screenshots=[str(tmp_path / "missing.png")],
    )
    (tmp_path / "report_r_shot.json").write_text(rep.model_dump_json(), encoding="utf-8")

    hs = HistoryScreen()
    try:
        hs.table.selectRow(0)
        hs._on_select(0)
        hs._switch_tab("Screenshots")
        assert hs.shot_panel.isHidden() is False
        assert hs.shot_list.count() == 1
    finally:
        hs.close()
