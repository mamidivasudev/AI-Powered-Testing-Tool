"""Agent-level regression tests: no false PASS, no false FAIL/BLOCKED from model mistakes."""

from __future__ import annotations

import json
from typing import Any

import pytest

from ai.ollama.client import OllamaError
from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.models import ExecutionStatus
from demo_application.server import HMSDemoServer


class Scripted:
    def __init__(self, fn, planner_down: bool = True) -> None:  # type: ignore[no-untyped-def]
        self.fn, self.planner_down, self.n = fn, planner_down, 0

    def chat_json(self, messages: list[dict[str, str]], **_: Any) -> dict[str, Any]:
        if "QA Test Planner" in messages[0]["content"]:
            raise OllamaError("planner down")
        self.n += 1
        return self.fn(json.loads(messages[-1]["content"]), self.n)


@pytest.fixture()
def base():
    srv = HMSDemoServer()
    url = srv.start()
    try:
        yield url
    finally:
        srv.stop()


def _run(base: str, fn, expected: list[str]):  # type: ignore[no-untyped-def]
    s = AppSettings()
    s.execution.headless = True
    s.execution.record_trace = False
    orch = AgentOrchestrator(settings=s, ollama_client=Scripted(fn))  # type: ignore[arg-type]
    return orch.run(
        url=base + "/login",
        objective="Log in and verify the dashboard",
        expected_results=expected,
        secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
    )


def _ref(page: dict[str, Any], needle: str, tag: str | None = None) -> str:
    for el in page["elements"]:
        if tag and el["tag"] != tag:
            continue
        if needle in f"{el.get('label','')} {el.get('placeholder','')} {el.get('text','')}".lower():
            return el["ref"]
    raise AssertionError(needle)


def _login_steps(p: dict[str, Any], step: int) -> dict[str, Any]:
    page = p["current_page"]
    if step == 1:
        return {"tool_name": "fill", "arguments": {"element_ref": _ref(page, "user", "input"), "value": "{{TEST_USERNAME}}"}}
    if step == 2:
        return {"tool_name": "fill", "arguments": {"element_ref": _ref(page, "pass", "input"), "value": "{{TEST_PASSWORD}}"}}
    return {"tool_name": "click", "arguments": {"element_ref": _ref(page, "login", "button")}}


def test_no_false_pass_without_any_verification(base: str) -> None:
    rep = _run(base, lambda p, n: {"tool_name": "press_key", "arguments": {"key": "Tab"}} if n == 1 else {"tool_name": "finish_test", "arguments": {}}, [])
    assert rep.status != ExecutionStatus.PASS


def test_unknown_tool_is_retried_not_blocked(base: str) -> None:
    def fn(p, n):  # type: ignore[no-untyped-def]
        if n == 1:
            return {"tool_name": "type_text", "arguments": {}}
        return _login_steps(p, n - 1)

    rep = _run(base, fn, ["Welcome to HMS Dashboard"])
    assert rep.status == ExecutionStatus.PASS
    assert rep.safety_events == []
    assert rep.steps[0].status == "ERROR"


def test_relative_navigation_is_resolved(base: str) -> None:
    rep = _run(
        base,
        lambda p, n: {"tool_name": "navigate", "arguments": {"url": "/login"}} if n == 1 else {"tool_name": "stop_test", "arguments": {}},
        ["Welcome to HMS Dashboard"],
    )
    assert rep.status != ExecutionStatus.BLOCKED and rep.safety_events == []


def test_wrong_ai_verify_does_not_fail_the_run(base: str) -> None:
    def fn(p, n):  # type: ignore[no-untyped-def]
        if n == 1:
            return {"tool_name": "verify_text", "arguments": {"expected_text": "Dashboard loaded"}}
        return _login_steps(p, n - 1)

    rep = _run(base, fn, ["Welcome to HMS Dashboard"])
    assert rep.status == ExecutionStatus.PASS


def test_consecutive_failures_end_run_as_incomplete(base: str) -> None:
    rep = _run(base, lambda p, n: {"tool_name": "click", "arguments": {"element_ref": f"e{900 + n}"}}, ["Welcome to HMS Dashboard"])
    assert rep.status == ExecutionStatus.INCOMPLETE
    assert "consecutive" in rep.summary


def test_trace_saved_for_failed_run(base: str, tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = AppSettings()
    s.execution.headless = True
    orch = AgentOrchestrator(settings=s, ollama_client=Scripted(lambda p, n: {"tool_name": "stop_test", "arguments": {}}))  # type: ignore[arg-type]
    rep = orch.run(url=base + "/login", objective="x", expected_results=["Never shown"])
    assert rep.status != ExecutionStatus.PASS
    from pathlib import Path

    assert rep.trace_path and Path(rep.trace_path).exists()
