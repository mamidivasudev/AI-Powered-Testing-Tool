"""Unit tests for AuthenticatedMenuExplorer (auto-login + menu/tab smoke crawler)."""

from __future__ import annotations

from config.settings import AppSettings
from core.agent.menu_crawler import AuthenticatedMenuExplorer
from core.models import ExecutionStatus
from demo_application.server import HMSDemoServer


def test_authenticated_menu_explorer_logs_in_and_visits_menus() -> None:
    server = HMSDemoServer()
    base = server.start()
    try:
        settings = AppSettings()
        settings.execution.headless = True
        settings.execution.replay_step_delay_sec = 0.0
        settings.execution.allowed_hosts = ["127.0.0.1", "localhost"]
        port = base.rsplit(":", 1)[-1].split("/", 1)[0]
        if port.isdigit():
            settings.execution.allowed_hosts = [f"127.0.0.1:{port}", f"localhost:{port}"]

        events: list[dict] = []
        report = AuthenticatedMenuExplorer(settings).run(
            url=f"{base}/login",
            username="demo",
            password="demo123",
            event_callback=events.append,
        )
        assert report.status == ExecutionStatus.PASS, report.summary
        assert len(report.goals) >= 1
        assert all("logout" not in g.description.lower() for g in report.goals)
        assert any(ev.get("type") == "step" for ev in events)
    finally:
        server.stop()
