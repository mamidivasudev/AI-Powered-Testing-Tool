"""Phase 3 tests for PySide6 UI shell, ProjectStore, and Pause/Resume orchestrator events."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.models import ExecutionStatus
from demo_application.server import HMSDemoServer
from services.projects.store import ProjectStore
from ui.main_window import MainWindow


def test_project_store_defaults_and_persistence(tmp_path: Path) -> None:
    store = ProjectStore(path=tmp_path / "projects.json")
    projects = store.load()
    assert len(projects) == 1
    assert projects[0].name == "Hospital Management"
    prod = [e for e in projects[0].environments if e.name == "Production"][0]
    assert prod.read_only is True
    assert prod.allow_destructive is False


def test_pyside6_main_window_navigation_and_themes() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None
    win = MainWindow()
    try:
        assert win.stack.count() == 10
        for idx in range(10):
            win.switch_to(idx)
            assert win.stack.currentIndex() == idx
        win.apply_theme("Light")
        win.apply_theme("Dark")
    finally:
        win.close()


def test_orchestrator_pause_resume_and_live_events() -> None:
    server = HMSDemoServer()
    base = server.start()
    settings = AppSettings()
    settings.execution.headless = True
    pause_event = threading.Event()
    events: list[dict[str, Any]] = []

    class QuickOllama:
        def __init__(self) -> None:
            self.step = 0

        def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
            self.step += 1
            page = json.loads(messages[-1]["content"])["current_page"]
            if self.step == 1:
                ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "user" in e["placeholder"].lower()][0]
                return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "demo"}}
            if self.step == 2:
                ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "pass" in e["placeholder"].lower()][0]
                return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "demo123"}}
            ref = [e["ref"] for e in page["elements"] if e["tag"] == "button"][0]
            return {"tool_name": "click", "arguments": {"element_ref": ref}}

    def on_event(ev: dict[str, Any]) -> None:
        events.append(ev)
        if ev.get("type") == "step" and ev.get("step_number") == 1:
            pause_event.set()
            threading.Timer(0.35, pause_event.clear).start()

    try:
        orch = AgentOrchestrator(settings=settings, ollama_client=QuickOllama())  # type: ignore[arg-type]
        report = orch.run(
            url=f"{base}/login",
            objective="Login with pause/resume",
            expected_results=["Welcome to HMS Dashboard"],
            pause_event=pause_event,
            event_callback=on_event,
        )
        assert report.status == ExecutionStatus.PASS
        assert any(ev.get("type") == "step" for ev in events)
        assert any(ev.get("type") == "status" and "Paused" in ev.get("text", "") for ev in events)
    finally:
        server.stop()


def test_saved_recordings_dropdown_loads_and_selects_recording(tmp_path: Path) -> None:
    from core.models import RecordedStep, Recording
    from database.repositories.db import DatabaseManager
    from services.recordings.service import RecordingService
    from services.test_cases.service import TestCaseService

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "test_saved.db")
    tc = TestCaseService(db).create(
        name="My Login Flow",
        instruction="Log into demo",
        expected_results="Dashboard",
        url="https://example.com/login",
    )
    rec = Recording(
        base_url="https://example.com/login",
        steps=[RecordedStep(index=1, action="click", value="")],
    )
    RecordingService(db).save(tc.id, rec, make_active=True)

    win = MainWindow()
    try:
        screen = win.ai_testing
        screen.db = db
        screen._refresh_saved_recordings()
        idx = screen.saved_rec_combo.findData(tc.id)
        assert idx > 0
        screen.saved_rec_combo.setCurrentIndex(idx)
        assert screen._active_test_case_id == tc.id
        assert screen._active_recording is not None
        assert screen.url_input.text() == "https://example.com/login"
        assert screen.expected_input.text() == "Dashboard"

        # Delete selected recording with Yes confirmation
        from PySide6.QtWidgets import QMessageBox

        orig_q = QMessageBox.question
        QMessageBox.question = staticmethod(lambda *a, **kw: QMessageBox.StandardButton.Yes)  # type: ignore[assignment]
        try:
            screen._delete_selected_recording()
        finally:
            QMessageBox.question = orig_q  # type: ignore[assignment]
        assert screen.saved_rec_combo.findData(tc.id) == -1
        assert screen._active_recording is None
    finally:
        win.close()


def test_failure_bug_panel_and_log_bug(tmp_path: Path, monkeypatch: Any) -> None:
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    from core.models import ExecutionReport, ExecutionStepRecord
    from database.repositories.db import DatabaseManager
    from services.defects.service import DefectService

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    db = DatabaseManager(tmp_path / "test_bug.db")
    win = MainWindow()
    try:
        screen = win.ai_testing
        screen.db = db
        fail_report = ExecutionReport(
            run_id="run123",
            objective="Login flow",
            url="https://example.com/login",
            status=ExecutionStatus.FAIL,
            started_at="2026-12-07T10:00:00",
            summary="Button not found",
            console_errors=["Uncaught TypeError: x is null"],
            failed_requests=["500 POST /api/login"],
            steps=[
                ExecutionStepRecord(
                    step_number=1,
                    phase="REPLAY",
                    tool_name="click",
                    result_summary="Element missing",
                    status="ERROR",
                )
            ],
        )
        screen._on_finished(fail_report)
        assert not screen.bug_card.isHidden()
        assert "Button not found" in screen.bug_summary_lbl.text()
        assert "Console Errors (1)" in screen.bug_summary_lbl.text()

        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Login button missing", True))
        monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: QMessageBox.StandardButton.Ok)
        screen._log_bug_from_last_run()
        defects = DefectService(db).list_all()
        assert len(defects) == 1
        assert defects[0].title == "Login button missing"

        pass_report = fail_report.model_copy(update={"status": ExecutionStatus.PASS, "summary": "OK"})
        screen._on_finished(pass_report)
        assert screen.bug_card.isHidden()
    finally:
        win.close()


def test_ensure_host_allowed_prompts_and_adds_host(tmp_path: Path, monkeypatch: Any) -> None:
    from PySide6.QtWidgets import QMessageBox

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        screen = win.ai_testing
        screen.project_store = ProjectStore(path=tmp_path / "projects.json")
        screen._projects = screen.project_store.load()
        screen.project_combo.setCurrentIndex(0)
        screen.env_combo.setCurrentIndex(0)

        # Existing allowed host (localhost) should pass without prompting
        assert screen._ensure_host_allowed("http://127.0.0.1:8080/login") is True

        # Unrecognized host should prompt and, on Yes, persist to allowed_hosts
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        assert screen._ensure_host_allowed("https://malvitha.com/admin") is True
        env = screen._projects[0].environments[0]
        assert "malvitha.com" in env.allowed_hosts

        # Already added now, should pass even if user would decline
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
        assert screen._ensure_host_allowed("https://malvitha.com/admin") is True
    finally:
        win.close()
