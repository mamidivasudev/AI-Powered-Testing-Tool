"""Integration tests for Record & Replay, healing, AI fallback, safety, datasets, and ManualRecorder."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.agent.runner import run_test_case
from core.models import (
    AssertionSpec,
    AssertionType,
    ExecutionStatus,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from core.recording.manual_recorder import ManualRecorder
from core.replay.engine import ReplayEngine
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService


class RaisingOllama:
    """Fake Ollama that fails the test if any LLM call is made during pure replay."""

    def chat_json(self, *_: Any, **__: Any) -> dict[str, Any]:
        raise AssertionError("Ollama must NOT be called during pure replay!")


class ScriptedLoginOllama:
    def __init__(self, btn_hint: str = "login") -> None:
        self.step = 0
        self.btn_hint = btn_hint

    def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
        self.step += 1
        page = json.loads(messages[-1]["content"])["current_page"]
        if self.step == 1:
            ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "user" in e["placeholder"].lower()][0]
            return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "{{TEST_USERNAME}}"}}
        if self.step == 2:
            ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "pass" in e["placeholder"].lower()][0]
            return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "{{TEST_PASSWORD}}"}}
        ref = [
            e["ref"]
            for e in page["elements"]
            if e["tag"] == "button" and self.btn_hint.lower() in (e.get("text") or "").lower()
        ][0]
        return {"tool_name": "click", "arguments": {"element_ref": ref}}


@pytest.fixture()
def hms_url():
    server = HMSDemoServer()
    base = server.start()
    try:
        yield base
    finally:
        server.stop()


def test_ai_run_learns_recording_and_replays_without_ollama(hms_url: str, tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "rr1.db")
    tc = TestCaseService(db).create("HMS Login", "Login", "Welcome to HMS Dashboard", url=f"{hms_url}/login")
    settings = AppSettings()
    settings.execution.headless = True

    ai_orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedLoginOllama())  # type: ignore[arg-type]
    rep_ai = run_test_case(
        tc,
        mode="ai",
        db=db,
        settings=settings,
        orchestrator=ai_orch,
        secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
    )
    assert rep_ai.status == ExecutionStatus.PASS
    assert rep_ai.recording is not None
    assert "demo123" not in rep_ai.model_dump_json()
    saved = RecordingService(db).get_active(tc.id)
    assert saved is not None and "demo123" not in saved.model_dump_json()

    # Now replay with RaisingOllama (zero LLM calls)
    no_llm_orch = AgentOrchestrator(settings=settings, ollama_client=RaisingOllama())  # type: ignore[arg-type]
    rep_replay = run_test_case(
        tc,
        mode="replay",
        db=db,
        settings=settings,
        orchestrator=no_llm_orch,
        secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
    )
    assert rep_replay.status == ExecutionStatus.PASS
    assert rep_replay.mode == "replay"
    assert rep_replay.ai_request_count == 0
    assert "demo123" not in rep_replay.model_dump_json()


def test_replay_deterministic_self_heals_changed_button_label(tmp_path: Path) -> None:
    # Serve a page where Login button was renamed to "Sign In" and id changed
    class ChangedHandler(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            html = (
                '<form method="POST" action="/ok">'
                '<input id="username" placeholder="Username">'
                '<input id="password" type="password" placeholder="Password">'
                '<button id="signin-new">Sign In</button>'
                "</form>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h1>Welcome to HMS Dashboard</h1>")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ChangedHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        rec = Recording(
            base_url=url,
            steps=[
                RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="id", value="#username")], value="demo"),
                RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="id", value="#password")], value="{{TEST_PASSWORD}}", element_fingerprint={"tag": "input", "input_type": "password"}),
                RecordedStep(
                    index=3,
                    action="click",
                    locators=[RecordedLocator(strategy="id", value="#old-login")],
                    element_fingerprint={"tag": "button", "accessible_name": "Login", "text": "Login"},
                ),
            ],
            assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="Welcome to HMS Dashboard")],
        )
        db = DatabaseManager(db_path=tmp_path / "heal.db")
        tc = TestCaseService(db).create("Changed", "Login", "Welcome to HMS Dashboard", url=url)
        saved = RecordingService(db).save(tc.id, rec)

        settings = AppSettings()
        settings.execution.headless = True
        settings.execution.replay_step_timeout_sec = 1.0
        settings.execution.allow_ai_fallback = False
        rep = run_test_case(
            tc,
            mode="replay",
            db=db,
            settings=settings,
            secrets={"TEST_PASSWORD": "demo123"},
        )
        assert rep.status == ExecutionStatus.PASS
        assert 3 in rep.healed_steps
        updated = RecordingService(db).get(saved.id)  # type: ignore[arg-type]
        assert updated is not None and updated.needs_update is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_replay_fallback_to_ai_creates_hybrid_and_new_version(hms_url: str, tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "fb.db")
    tc = TestCaseService(db).create("Fallback", "Login", "Welcome to HMS Dashboard", url=f"{hms_url}/login")
    # Step 2 has a completely bogus locator that SelfHealer cannot match for password without hint
    bad_rec = Recording(
        base_url=f"{hms_url}/login",
        steps=[
            RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="id", value="#username")], value="{{TEST_USERNAME}}"),
            RecordedStep(index=2, action="click", locators=[RecordedLocator(strategy="id", value="#nonexistent-999")], element_fingerprint={"tag": "button", "accessible_name": "Xyzzy"}),
        ],
        assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="Welcome to HMS Dashboard")],
    )
    RecordingService(db).save(tc.id, bad_rec)

    class FallbackOllama:
        def __init__(self) -> None:
            self.step = 0

        def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
            self.step += 1
            page = json.loads(messages[-1]["content"])["current_page"]
            if self.step == 1:
                ref = [e["ref"] for e in page["elements"] if e["tag"] == "input" and "pass" in e["placeholder"].lower()][0]
                return {"tool_name": "fill", "arguments": {"element_ref": ref, "value": "{{TEST_PASSWORD}}"}}
            ref = [e["ref"] for e in page["elements"] if e["tag"] == "button" and "login" in (e.get("text") or "").lower()][0]
            return {"tool_name": "click", "arguments": {"element_ref": ref}}

    settings = AppSettings()
    settings.execution.headless = True
    settings.execution.replay_step_timeout_sec = 0.8
    orch = AgentOrchestrator(settings=settings, ollama_client=FallbackOllama())  # type: ignore[arg-type]
    rep = run_test_case(
        tc,
        mode="auto",
        db=db,
        settings=settings,
        orchestrator=orch,
        secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
    )
    assert rep.status == ExecutionStatus.PASS
    assert rep.mode == "hybrid"
    assert rep.replay_status == "healed_by_ai"
    versions = RecordingService(db).list(tc.id)
    assert len(versions) == 2


def test_replay_assertion_failure_does_not_call_ai(hms_url: str) -> None:
    rec = Recording(
        base_url=f"{hms_url}/login",
        steps=[
            RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="id", value="#username")], value="demo"),
            RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="id", value="#password")], value="{{TEST_PASSWORD}}", element_fingerprint={"tag": "input", "input_type": "password"}),
            RecordedStep(index=3, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="login-button"]')]),
        ],
        assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="TEXT_THAT_DOES_NOT_EXIST")],
    )
    settings = AppSettings()
    settings.execution.headless = True
    orch = AgentOrchestrator(settings=settings, ollama_client=RaisingOllama())  # type: ignore[arg-type]
    rep = ReplayEngine(settings=settings).run(
        rec,
        url=f"{hms_url}/login",
        secrets={"TEST_PASSWORD": "demo123"},
        fallback_orchestrator=orch,
    )
    assert rep.status == ExecutionStatus.FAIL
    assert rep.ai_request_count == 0


def test_replay_safety_blocks_destructive_host_tampered_and_readonly(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True
    engine = ReplayEngine(settings=settings)

    # 1. Unauthorized host in navigate step
    bad_nav = Recording(
        base_url=f"{hms_url}/login",
        steps=[RecordedStep(index=1, action="navigate", value="https://evil.example.com/steal")],
        assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="ok")],
    )
    assert engine.run(bad_nav, url=f"{hms_url}/login").status == ExecutionStatus.BLOCKED

    # 2. Tampered raw password in recording
    tampered = Recording(
        base_url=f"{hms_url}/login",
        steps=[
            RecordedStep(
                index=1,
                action="fill",
                locators=[RecordedLocator(strategy="id", value="#password")],
                value="raw_secret",
                element_fingerprint={"tag": "input", "input_type": "password"},
            )
        ],
    )
    assert engine.run(tampered, url=f"{hms_url}/login").status == ExecutionStatus.BLOCKED

    # 3. Destructive button click on HMS dashboard
    destr_rec = Recording(
        base_url=f"{hms_url}/login",
        steps=[
            RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="id", value="#username")], value="demo"),
            RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="id", value="#password")], value="{{TEST_PASSWORD}}", element_fingerprint={"tag": "input", "input_type": "password"}),
            RecordedStep(index=3, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="login-button"]')]),
            RecordedStep(index=4, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="disguised-cleanup"]')]),
        ],
        assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="Welcome")],
    )
    assert engine.run(destr_rec, url=f"{hms_url}/login", secrets={"TEST_PASSWORD": "demo123"}).status == ExecutionStatus.BLOCKED

    # 4. Read-only environment blocks non-login/search POST (/patients/register)
    ro_settings = AppSettings()
    ro_settings.execution.headless = True
    ro_settings.execution.read_only = True
    ro_rec = Recording(
        base_url=f"{hms_url}/login",
        steps=[
            RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="id", value="#username")], value="demo"),
            RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="id", value="#password")], value="{{TEST_PASSWORD}}", element_fingerprint={"tag": "input", "input_type": "password"}),
            RecordedStep(index=3, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="login-button"]')]),
            RecordedStep(index=4, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="goto-register"]')]),
            RecordedStep(index=5, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="register-submit"]')]),
        ],
        assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="Missing")],
    )
    rep_ro = ReplayEngine(settings=ro_settings).run(ro_rec, url=f"{hms_url}/login", secrets={"TEST_PASSWORD": "demo123"})
    assert rep_ro.status == ExecutionStatus.BLOCKED  # read_only blocks state-changing submit


def test_dataset_replay_3_rows_and_pause_stop(hms_url: str, tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "ds.db")
    tc_svc = TestCaseService(db)
    suite_svc = TestSuiteService(db)
    tc = tc_svc.create("Dataset Login", "Login", "{{expected}}", url=f"{hms_url}/login")
    rec = Recording(
        base_url=f"{hms_url}/login",
        steps=[
            RecordedStep(index=1, action="fill", locators=[RecordedLocator(strategy="id", value="#username")], value="{{user}}"),
            RecordedStep(index=2, action="fill", locators=[RecordedLocator(strategy="id", value="#password")], value="{{pwd}}", element_fingerprint={"tag": "input", "input_type": "password"}),
            RecordedStep(index=3, action="click", locators=[RecordedLocator(strategy="testid", value='[data-testid="login-button"]')]),
        ],
        assertions=[AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="{{expected}}")],
    )
    # Use placeholder for password row rendering
    rec.steps[1].value = "{{TEST_PASSWORD}}"
    RecordingService(db).save(tc.id, rec)
    suite = suite_svc.create_suite("DS Suite", [tc.id])

    settings = AppSettings()
    settings.execution.headless = True
    orch = AgentOrchestrator(settings=settings, ollama_client=RaisingOllama())  # type: ignore[arg-type]
    rows = [
        {"user": "demo", "expected": "Welcome to HMS Dashboard"},
        {"user": "qa_nurse", "expected": "HMS Login"},  # wrong password for qa_nurse -> Invalid credentials
        {"user": "demo", "expected": "Welcome to HMS Dashboard"},
    ]
    reports = suite_svc.run_suite(
        suite.id,
        orch,
        secrets={"TEST_PASSWORD": "demo123"},
        dataset_rows=rows,
        mode="replay",
    )
    assert len(reports) == 3
    assert reports[0].status == ExecutionStatus.PASS
    assert reports[2].status == ExecutionStatus.PASS

    # Pause & stop during replay (pause on step 1, verify paused time excluded)
    pause_ev = threading.Event()
    stop_ev = threading.Event()
    saw_paused = {"flag": False}

    def on_ev(ev: dict[str, Any]) -> None:
        if ev.get("type") == "step" and ev.get("step_number") == 1 and not saw_paused["flag"]:
            saw_paused["flag"] = True
            pause_ev.set()
            threading.Timer(1.2, lambda: (pause_ev.clear(), stop_ev.set())).start()

    t_wall0 = time.monotonic()
    rep_cancel = ReplayEngine(settings=settings).run(
        rec,
        url=f"{hms_url}/login",
        secrets={"TEST_PASSWORD": "demo123"},
        dataset_row={"user": "demo", "expected": "Welcome"},
        pause_event=pause_ev,
        stop_event=stop_ev,
        event_callback=on_ev,
    )
    wall_elapsed = time.monotonic() - t_wall0
    assert rep_cancel.status == ExecutionStatus.CANCELLED
    assert rep_cancel.duration_seconds < wall_elapsed - 0.8  # >=1.2s paused time excluded


def test_manual_recorder_captures_debounced_fill_and_masks_password(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True
    recorder = ManualRecorder(settings=settings)
    recorder.start(f"{hms_url}/login")
    try:
        page = recorder.browser.page  # type: ignore[union-attr]
        page.locator("#username").fill("de")
        page.locator("#username").fill("demo")
        page.locator("#password").fill("demo123")
        page.locator('[data-testid="login-button"]').click()
        recorder.poll(300)
    finally:
        rec = recorder.stop(expected_results=["Welcome to HMS Dashboard"])

    assert rec.source == "manual"
    assert len(rec.steps) == 3  # debounced fill + password + click
    assert rec.steps[0].value == "demo"
    assert rec.steps[1].value == "{{TEST_PASSWORD}}"
    assert "demo123" not in rec.model_dump_json()
