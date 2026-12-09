"""Deep Auto Explore: form testing against the HMS demo app (safety-gated, opt-in submits)."""

from __future__ import annotations

import pytest

from config.settings import AppSettings
from core.agent.menu_crawler import AuthenticatedMenuExplorer
from core.models import ExecutionStatus
from demo_application.server import HMSDemoServer


@pytest.fixture()
def server():
    srv = HMSDemoServer()
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


def _run(srv: HMSDemoServer, **kw):
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.max_actions = 12
    port = srv.base_url.rsplit(":", 1)[-1]
    s.execution.allowed_hosts = [f"127.0.0.1:{port}", f"localhost:{port}"]
    return AuthenticatedMenuExplorer(s).run(url=f"{srv.base_url}/login", username="demo", password="demo123", **kw)


def test_deep_without_submit_flag_never_posts_or_deletes(server: HMSDemoServer) -> None:
    before = [dict(p) for p in server.state.patients]
    rep = _run(server, deep=True, submit_forms=False)
    assert rep.status == ExecutionStatus.PASS, rep.summary
    assert server.state.patients == before  # nothing created, nothing deleted
    descs = [g.description for g in rep.goals if g.goal_id.startswith("F")]
    assert any("Search" in d for d in descs)  # GET search form was exercised
    assert not any("register" in d.lower() and "valid submit" in d for d in descs)
    assert "skipped" in rep.summary


def test_deep_with_submit_creates_test_data_but_skips_destructive_forms(server: HMSDemoServer) -> None:
    before_ids = {p["id"] for p in server.state.patients}
    rep = _run(server, deep=True, submit_forms=True)
    assert rep.status == ExecutionStatus.PASS, rep.summary + " | " + "; ".join(
        f"{g.description}: {g.actual_result}" for g in rep.goals if g.status.value != "Completed"
    )
    after = server.state.patients
    assert before_ids <= {p["id"] for p in after}  # nothing deleted (delete / cleanup forms were skipped)
    assert any(p["name"] == "QA AutoTest" for p in after)  # registration form got sample data
    assert not any("delete" in g.description.lower() for g in rep.goals)
    assert any(s.tool_name == "form_test" for s in rep.steps)
