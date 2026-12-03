"""Phase 4 unit & integration tests: SQLite DB, Keyring credentials, Test Cases/Suites, Datasets, Reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.credentials.manager import CredentialManager
from core.models import ExecutionReport, ExecutionStatus, ExecutionStepRecord, Goal, GoalStatus
from database.models.entities import CredentialRefRow
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from reporting.exporters.exporter import ReportExporter
from services.datasets.service import DatasetService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService


def test_sqlite_persistence_and_credential_isolation(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "test.db")
    cred_mgr = CredentialManager(db)
    cred_mgr.set_credential("QA_ADMIN", "qa_user", "TopSecret#99")

    # Verify password is NOT stored in SQLite
    with db.session() as s:
        row = s.query(CredentialRefRow).filter_by(alias="QA_ADMIN").first()
        assert row is not None
        assert row.username == "qa_user"
        assert "TopSecret#99" not in str(row.__dict__)

    secrets = cred_mgr.get_secrets_for_alias("QA_ADMIN")
    assert secrets["TEST_USERNAME"] == "qa_user"
    assert secrets["TEST_PASSWORD"] == "TopSecret#99"
    cred_mgr.delete_credential("QA_ADMIN")

    rep = ExecutionReport(
        run_id="run001",
        objective="Test DB save",
        url="http://127.0.0.1/login",
        status=ExecutionStatus.PASS,
        started_at="2026-12-03T16:00:00",
        ended_at="2026-12-03T16:00:05",
        duration_seconds=5.0,
        total_actions=1,
        steps=[ExecutionStepRecord(step_number=1, phase="ACT", tool_name="click", result_summary="OK", status="OK")],
        goals=[Goal(goal_id="G1", description="Check", status=GoalStatus.COMPLETED)],
        summary="Passed",
    )
    db.save_execution_report(rep)
    runs = db.list_runs()
    assert len(runs) == 1
    assert runs[0].run_id == "run001"


def test_test_cases_and_datasets_csv_excel_json(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "tc.db")
    tc_svc = TestCaseService(db)
    tc = tc_svc.create("Login Valid", "Login with {{user}}", "Welcome", url="http://127.0.0.1/login")
    assert tc.version == 1
    tc_v2 = tc_svc.update(tc.id, "Login Valid", "Login with {{user}} updated", "Welcome", url="http://127.0.0.1/login")
    assert tc_v2.version == 2
    copy = tc_svc.duplicate(tc.id)
    assert "(Copy)" in copy.name

    ds_svc = DatasetService(db)
    csv_file = tmp_path / "data.csv"
    csv_file.write_text("user,expected\ndemo,Welcome\n", encoding="utf-8")
    t1, rows1 = ds_svc.parse_file(csv_file)
    assert t1 == "csv" and rows1[0]["user"] == "demo"

    xlsx_file = tmp_path / "data.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["user", "expected"])
    ws.append(["qa_nurse", "Dashboard"])
    wb.save(xlsx_file)
    t2, rows2 = ds_svc.parse_file(xlsx_file)
    assert t2 == "excel" and rows2[0]["user"] == "qa_nurse"

    rendered = ds_svc.render_template("User={{user}} ID={{UNIQUE_ID}} TS={{TIMESTAMP}}", rows2[0])
    assert "User=qa_nurse" in rendered and "{{" not in rendered


def test_suite_execution_and_exporters(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "suite.db")
    tc_svc = TestCaseService(db)
    suite_svc = TestSuiteService(db)
    server = HMSDemoServer()
    base = server.start()

    class MockLoginOllama:
        def __init__(self) -> None:
            self.step = 0

        def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
            self.step += 1
            page = json.loads(messages[-1]["content"])["current_page"]
            idx = (self.step - 1) % 3
            if idx == 0:
                ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "user" in e["placeholder"].lower()][0]
                return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "demo"}}
            if idx == 1:
                ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "pass" in e["placeholder"].lower()][0]
                return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "demo123"}}
            ref = [e["ref"] for e in page["elements"] if e["tag"] == "button"][0]
            return {"tool_name": "click", "arguments": {"element_ref": ref}}

    try:
        tc1 = tc_svc.create("HMS Login 1", "Login", "Welcome to HMS Dashboard", url=f"{base}/login")
        tc2 = tc_svc.create("HMS Login 2", "Login", "Welcome to HMS Dashboard", url=f"{base}/login")
        suite = suite_svc.create_suite("Smoke", [tc1.id, tc2.id], stop_on_failure=True)

        settings = AppSettings()
        settings.execution.headless = True
        orch = AgentOrchestrator(settings=settings, ollama_client=MockLoginOllama())  # type: ignore[arg-type]
        reports = suite_svc.run_suite(suite.id, orch)
        assert len(reports) == 2
        assert all(r.status == ExecutionStatus.PASS for r in reports)

        exporter = ReportExporter(output_dir=tmp_path / "exports")
        assert exporter.export_html(reports[0]).stat().st_size > 200
        assert exporter.export_pdf(reports[0]).stat().st_size > 200
        assert exporter.export_excel(reports[0]).stat().st_size > 500
        assert exporter.export_json(reports[0]).stat().st_size > 100
    finally:
        server.stop()
