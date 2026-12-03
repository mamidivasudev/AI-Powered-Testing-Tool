"""Phase 2 integration tests: multi-page HMS form + table, approvals, delayed elements, tabs & iframes."""

from __future__ import annotations

import json
from typing import Any

import pytest

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.browser.engine import BrowserEngine
from core.models import ApprovalDecision, ApprovalRequest, ExecutionStatus
from core.observation.dom_observer import DOMObserver
from demo_application.server import HMSDemoServer


class ScriptedOllama:
    def __init__(self, script_fn) -> None:  # type: ignore[no-untyped-def]
        self.script_fn = script_fn
        self.step = 0

    def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
        self.step += 1
        payload = json.loads(messages[-1]["content"])
        return self.script_fn(payload, self.step)


@pytest.fixture()
def hms_url():
    server = HMSDemoServer()
    base = server.start()
    try:
        yield base
    finally:
        server.stop()


def _find_ref(obs: dict[str, Any], needle: str, tag: str | None = None) -> str:
    for el in obs["elements"]:
        if tag and el.get("tag") != tag:
            continue
        blob = f"{el.get('label','')} {el.get('placeholder','')} {el.get('text','')}".lower()
        if needle.lower() in blob:
            return el["ref"]
    raise AssertionError(f"Element '{needle}' (tag={tag}) not found")


def test_multipage_patient_registration_with_approval_and_table_verify(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True
    settings.execution.require_approval_for_sensitive = True

    approvals_requested: list[ApprovalRequest] = []

    def approve_once(req: ApprovalRequest) -> ApprovalDecision:
        approvals_requested.append(req)
        return ApprovalDecision.APPROVE_ONCE

    def decide(payload: dict[str, Any], step: int) -> dict[str, Any]:
        page = payload["current_page"]
        if step == 1:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "username", "input"), "value": "demo"}}
        if step == 2:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "password", "input"), "value": "demo123"}}
        if step == 3:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "login", "button")}}
        if step == 4:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "register new patient", "button")}}
        if step == 5:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "full name", "input"), "value": "Kavya Synthetic"}}
        if step == 6:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "age", "input"), "value": "29"}}
        if step == 7:
            return {"tool_name": "select_option", "arguments": {"element_ref": _find_ref(page, "gender", "select"), "value": "Female"}}
        if step == 8:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "mobile", "input"), "value": "9111222333"}}
        if step == 9:
            return {"tool_name": "check", "arguments": {"element_ref": _find_ref(page, "consent", "input")}}
        if step == 10:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "register patient", "button")}}
        if step == 11:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "go to patient list", "a")}}
        return {"tool_name": "verify_table", "arguments": {"element_ref": _find_ref(page, "table", "table"), "expected_text": "PAT-1003"}}

    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(decide))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Register synthetic patient Kavya Synthetic and verify PAT-1003 in Patient List.",
        expected_results=["Kavya Synthetic", "PAT-1003"],
        approval_callback=approve_once,
    )
    assert report.status == ExecutionStatus.PASS
    assert len(approvals_requested) == 1  # Register Patient submit triggered per-action approval


def test_human_approval_reject_blocks_sensitive_submit(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True
    settings.execution.require_approval_for_sensitive = True

    def decide(payload: dict[str, Any], step: int) -> dict[str, Any]:
        page = payload["current_page"]
        if step == 1:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "username", "input"), "value": "demo"}}
        if step == 2:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "password", "input"), "value": "demo123"}}
        if step == 3:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "login", "button")}}
        if step == 4:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "register new patient", "button")}}
        return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "register patient", "button")}}

    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(decide))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Attempt submit when reviewer rejects",
        expected_results=["PAT-1003"],
        approval_callback=lambda _: ApprovalDecision.REJECT,
    )
    assert report.status == ExecutionStatus.BLOCKED
    assert "REJECTED" in report.summary


def test_browser_tabs_iframes_and_delayed_element(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True
    browser = BrowserEngine(config=settings.execution)
    observer = DOMObserver()
    try:
        browser.start()
        # Verify delayed element on /appointments via login
        browser.navigate(f"{hms_url}/login")
        browser.fill("#username", "demo")
        browser.fill("#password", "demo123")
        browser.click('[data-testid="login-button"]')
        browser.navigate(f"{hms_url}/appointments")
        browser.wait_for_text("Clinic slots ready", timeout_ms=4000)
        assert browser.page.locator("#book-btn").is_enabled() is True

        # Verify back navigation
        browser.back()
        assert "/dashboard" in browser.page.url

        # Verify iframe switching + DOM observation inside iframe
        browser.page.set_content(
            '<h1 id="main-h1">Outer</h1>'
            '<iframe name="inner_frame" srcdoc="<button id=\'in-btn\'>Inside Frame</button>"></iframe>'
        )
        assert browser.switch_frame("inner_frame") == "inner_frame"
        obs = observer.observe(browser.active_target)
        assert any(el.text == "Inside Frame" for el in obs.elements)
        assert browser.switch_frame("main") == "main"

        # Verify tab switching
        p2 = browser._context.new_page()  # type: ignore[union-attr]
        p2.set_content("<h1>Second Tab</h1>")
        tabs = browser.list_tabs()
        assert len(tabs) == 2
        browser.switch_tab(1)
        assert "Second Tab" in browser.page.locator("h1").inner_text()
    finally:
        browser.close()
