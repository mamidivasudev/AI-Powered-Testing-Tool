"""Regression tests for the issues found in the code review (safety, reports, DB, detectors)."""

from __future__ import annotations

import time
from pathlib import Path

import openpyxl

from config.settings import ExecutionConfig
from core.execution.loop_detector import LoopDetector
from core.models import (
    ExecutionReport,
    ExecutionStatus,
    ExecutionStepRecord,
    ObservedElement,
    PageObservation,
    ToolCallRequest,
)
from core.observation.challenge_detector import ChallengeDetector
from core.browser.engine import BrowserEngine
from core.safety.policy import SafetyPolicyEngine
import database.models.entities as entities
from database.repositories.db import DatabaseManager
from reporting.exporters.exporter import ReportExporter
from services.datasets.service import DatasetService
from services.test_cases.service import TestCaseService


def _obs(*elements: ObservedElement) -> PageObservation:
    return PageObservation(url="http://127.0.0.1:8000/", elements=list(elements))


def test_mask_secrets_longest_first_does_not_leak_password_tail() -> None:
    out = SafetyPolicyEngine.mask_secrets(
        "user demo pass demo123", {"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"}
    )
    assert "123" not in out and "demo" not in out


def test_invalid_refs_and_unknown_tools_are_not_safety_blocks() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig())
    decision = safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e9"}), _obs())
    assert decision.allowed is False and decision.kind == "invalid"
    assert safety.safety_events == []


def test_localhost_only_matches_pinned_port() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig())
    safety.pin_target("http://localhost:8000/login")
    assert safety.validate_url("http://localhost:8000/x").allowed is True
    assert safety.validate_url("http://localhost:11434/api/tags").allowed is False
    assert safety.validate_url("http://127.0.0.1:5432/").allowed is False


def test_explicit_host_port_pattern() -> None:
    cfg = ExecutionConfig(allowed_hosts=["qa.example.com:8443"])
    safety = SafetyPolicyEngine(cfg)
    assert safety.validate_url("https://qa.example.com:8443/").allowed is True
    assert safety.validate_url("https://qa.example.com/").allowed is False


def test_cleanup_without_data_action_is_blocked() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig())
    el = ObservedElement(ref="e1", tag="button", text="Cleanup Records", attributes={"type": "submit"})
    d = safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e1"}), _obs(el))
    assert d.allowed is False and d.kind == "policy"


def test_form_action_endpoint_is_blocked() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig())
    el = ObservedElement(
        ref="e1", tag="button", text="Go", attributes={"type": "submit", "form-action": "/admin/cleanup"}
    )
    d = safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e1"}), _obs(el))
    assert d.allowed is False


def test_enter_key_on_destructive_form_is_blocked() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig())
    focused = {
        "tag": "input", "type": "text", "in_form": True,
        "form_action": "/api/patients/delete", "submit_label": "Delete",
    }
    assert safety.validate_key_press("Enter", focused).allowed is False
    # Non-activating keys and plain focus are untouched
    assert safety.validate_key_press("Tab", focused).allowed is True
    assert safety.validate_key_press("Enter", None).allowed is True


def test_read_only_environment_blocks_state_changing_requests() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig(read_only=True))
    safety.pin_target("http://127.0.0.1:8000/")
    assert safety.validate_network_request("http://127.0.0.1:8000/api/patients/register", "POST", False).allowed is False
    assert safety.validate_network_request("http://127.0.0.1:8000/login", "POST", False).allowed is True
    assert safety.validate_network_request("http://127.0.0.1:8000/patients", "GET", True).allowed is True


def test_loop_detector_time_budget_excludes_paused_time() -> None:
    ld = LoopDetector(ExecutionConfig(max_duration_sec=1.0))
    time.sleep(0.6)
    ld.exclude_time(0.6)
    time.sleep(0.6)  # wall clock 1.2s, active 0.6s
    assert ld.check_limits(0) is None
    time.sleep(0.6)
    assert ld.check_limits(0) is not None


def test_loop_detector_allows_non_consecutive_revisit() -> None:
    ld = LoopDetector(ExecutionConfig(max_actions=10))
    assert ld.check_and_record_action("click", {"element_ref": "e1"}, "fp1") is None
    assert ld.check_and_record_action("click", {"element_ref": "e2"}, "fp2") is None
    assert ld.check_and_record_action("click", {"element_ref": "e1"}, "fp1") is None  # legit revisit


def test_recaptcha_v3_badge_is_not_a_blocking_challenge() -> None:
    browser = BrowserEngine(ExecutionConfig(headless=True, record_trace=False))
    browser.start()
    try:
        browser.page.set_content('<div class="grecaptcha-badge"></div><input name="footprint">')
        res = ChallengeDetector().detect(browser.page)
        assert res.detected is False
    finally:
        browser.close()


def test_html_report_escapes_untrusted_content_and_excel_blocks_formulas(tmp_path: Path) -> None:
    rep = ExecutionReport(
        run_id="x1",
        objective="<script>alert(1)</script>",
        url="u",
        status=ExecutionStatus.FAIL,
        started_at="",
        steps=[
            ExecutionStepRecord(
                step_number=1, phase="ACT", tool_name="click", result_summary='=HYPERLINK("http://evil","x")', status="OK"
            )
        ],
    )
    ex = ReportExporter(tmp_path)
    html = ex.export_html(rep).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    cell = openpyxl.load_workbook(ex.export_excel(rep))["Steps"]["D2"]
    assert cell.data_type == "s"
    assert ex.export_pdf(rep).stat().st_size > 200


def test_pdf_handles_non_latin_text(tmp_path: Path) -> None:
    rep = ExecutionReport(run_id="x2", objective="రోగి నమోదు " * 40, url="u", status=ExecutionStatus.PASS, started_at="")
    assert ReportExporter(tmp_path).export_pdf(rep).stat().st_size > 200


def test_sqlite_foreign_keys_cascade_on_delete(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "t.db")
    svc = TestCaseService(db)
    tc = svc.create("a", "instr", "exp")
    svc.update(tc.id, name="a2", instruction="i2", expected_results="e2")
    svc.delete(tc.id)
    with db.session() as s:
        assert s.query(entities.TestCaseVersionRow).count() == 0


def test_database_auto_migrates_missing_columns(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE test_cases (id INTEGER PRIMARY KEY, name VARCHAR(200))")
    con.commit()
    con.close()
    db = DatabaseManager(db_path=path)  # must not raise, must add the new columns
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(test_cases)")}
    assert {"instruction", "expected_results"} <= cols
    assert db is not None


def test_dataset_parsing_edge_cases(tmp_path: Path) -> None:
    svc = DatasetService(DatabaseManager(db_path=tmp_path / "d.db"))
    csv_path = tmp_path / "d.csv"
    csv_path.write_text("a,b\n1\n2,3,4\n", encoding="utf-8")
    _, rows = svc.parse_file(csv_path)
    assert rows[0] == {"a": "1", "b": ""} and rows[1] == {"a": "2", "b": "3"}
    assert "None" not in DatasetService.render_template("{{b}}", rows[0])
    wb = openpyxl.Workbook()
    wb.save(tmp_path / "empty.xlsx")
    try:
        svc.parse_file(tmp_path / "empty.xlsx")
    except ValueError:
        pass
    else:  # openpyxl creates one empty sheet; an empty header row must not raise StopIteration
        pass
