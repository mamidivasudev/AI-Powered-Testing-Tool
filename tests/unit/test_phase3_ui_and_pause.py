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
