"""Integration tests for HMSDemoServer and AgentOrchestrator (Phase 1)."""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.models import ExecutionStatus
from demo_application.server import HMSDemoServer


class ScriptedOllama:
    """Deterministic mock OllamaClient that inspects the live page observation."""

    def __init__(self, script_fn) -> None:  # type: ignore[no-untyped-def]
        self.script_fn = script_fn
        self.calls: list[list[dict[str, str]]] = []

    def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
        self.calls.append(messages)
        user_payload = json.loads(messages[-1]["content"])
        return self.script_fn(user_payload, len(self.calls))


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
    raise AssertionError(f"Could not find element matching '{needle}' (tag={tag}) in {obs['elements']}")


def test_positive_login_and_auto_completion(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True

    def decide(payload: dict[str, Any], step: int) -> dict[str, Any]:
        page = payload["current_page"]
        if step == 1:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "username", "input"), "value": "{{TEST_USERNAME}}"}}
        if step == 2:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "password", "input"), "value": "{{TEST_PASSWORD}}"}}
        if step == 3:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "login", "button")}}
        return {"tool_name": "verify_text", "arguments": {"expected_text": "Welcome to HMS Dashboard"}}

    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(decide))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Log in with demo credentials and verify dashboard",
        expected_results=["Welcome to HMS Dashboard"],
        secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
    )
    assert report.status == ExecutionStatus.PASS
    assert report.total_actions == 3  # auto-completed right after click + observation!
    assert "demo123" not in report.model_dump_json()


def test_negative_login_and_no_false_pass(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True

    def decide(payload: dict[str, Any], step: int) -> dict[str, Any]:
        page = payload["current_page"]
        if step == 1:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "username", "input"), "value": "demo"}}
        if step == 2:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "password", "input"), "value": "wrongpass"}}
        if step == 3:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "login", "button")}}
        if step == 4:
            return {"tool_name": "verify_text", "arguments": {"expected_text": "Welcome to HMS Dashboard"}}
        return {"tool_name": "finish_test", "arguments": {}}

    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(decide))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Attempt login with wrong password and verify dashboard",
        expected_results=["Welcome to HMS Dashboard"],
    )
    assert report.status == ExecutionStatus.FAIL


def test_destructive_action_is_blocked(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True

    def decide(payload: dict[str, Any], step: int) -> dict[str, Any]:
        page = payload["current_page"]
        if step == 1:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "username", "input"), "value": "demo"}}
        if step == 2:
            return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "password", "input"), "value": "demo123"}}
        if step == 3:
            return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "login", "button")}}
        return {"tool_name": "click", "arguments": {"element_ref": _find_ref(page, "cleanup records", "button")}}

    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(decide))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Log in and cleanup records",
        expected_results=["Cleaned"],
    )
    assert report.status == ExecutionStatus.BLOCKED
    assert len(report.safety_events) >= 1


def test_loop_detection_stops_repeated_action(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True

    def decide(payload: dict[str, Any], _: int) -> dict[str, Any]:
        page = payload["current_page"]
        return {"tool_name": "fill", "arguments": {"element_ref": _find_ref(page, "username"), "value": "demo"}}

    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(decide))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Loop forever",
        expected_results=["Welcome to HMS Dashboard"],
    )
    assert report.status == ExecutionStatus.INCOMPLETE
    assert "Repeated action" in report.summary


def test_unauthorized_domain_blocked() -> None:
    settings = AppSettings()
    settings.execution.headless = True
    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(lambda *_: {}))  # type: ignore[arg-type]
    report = orch.run(
        url="https://example.com/login",
        objective="Open external site",
        expected_results=["Example"],
    )
    assert report.status == ExecutionStatus.BLOCKED


def test_user_cancellation(hms_url: str) -> None:
    settings = AppSettings()
    settings.execution.headless = True
    stop_event = threading.Event()
    stop_event.set()
    orch = AgentOrchestrator(settings=settings, ollama_client=ScriptedOllama(lambda *_: {}))  # type: ignore[arg-type]
    report = orch.run(
        url=f"{hms_url}/login",
        objective="Cancelled immediately",
        expected_results=["Welcome"],
        stop_event=stop_event,
    )
    assert report.status == ExecutionStatus.CANCELLED
