"""Phase 5 tests: LangGraph state graph, Vision AI analyzer, FailureAnalyzer, SelfHealer."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip("langgraph", reason="optional dependency: pip install -r requirements-advanced.txt")

from ai.analysis.failure_analyzer import FailureAnalyzer
from ai.analysis.self_healer import SelfHealer
from ai.vision.analyzer import VisionAnalyzer
from core.agent.langgraph_runner import AgentGraphState, build_agent_state_graph
from core.models import (
    AssertionOutcome,
    ExecutionReport,
    ExecutionStatus,
    ObservedElement,
    PageObservation,
)


def test_langgraph_state_graph_execution() -> None:
    def observe(s: AgentGraphState) -> dict:
        return {"observation": {"step": s.get("step", 0)}}

    def decide(s: AgentGraphState) -> dict:
        return {"decision": {"tool": "click"}}

    def act(s: AgentGraphState) -> dict:
        return {"step": s.get("step", 0) + 1, "action_result": {"ok": True}}

    def verify(s: AgentGraphState) -> dict:
        done = s.get("step", 0) >= 2
        return {"goals_completed": done, "terminal_status": "PASS" if done else None}

    compiled = build_agent_state_graph(observe, decide, act, verify)
    final = compiled.invoke({"step": 0, "max_steps": 5})
    assert final["step"] == 2
    assert final["goals_completed"] is True
    assert final["terminal_status"] == "PASS"


def test_vision_analyzer_marks_unverified_fact(tmp_path: Path) -> None:
    img = tmp_path / "screen.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "message": {
            "content": '{"summary": "Login form visible", "detected_elements": ["Username", "Sign In"], "visible_errors": []}'
        }
    }
    mock_resp.raise_for_status.return_value = None

    with patch("ai.vision.analyzer.httpx.post", return_value=mock_resp):
        obs = VisionAnalyzer().analyze_screenshot(img, "What is on screen?")
    assert obs.summary == "Login form visible"
    assert obs.is_verified_fact is False


def test_failure_analyzer_separates_facts_from_hypotheses() -> None:
    rep = ExecutionReport(
        run_id="fail01",
        objective="Login",
        url="http://127.0.0.1/login",
        status=ExecutionStatus.FAIL,
        started_at="2026-12-03T16:00:00",
        assertions=[
            AssertionOutcome(assertion_id="A1", passed=False, expected_value="Dashboard", actual_value="Invalid credentials")
        ],
        console_errors=["500 Internal Server Error"],
        summary="Assertion failed",
    )
    analysis = FailureAnalyzer().analyze(rep, use_ai=False)
    assert any("Failed assertion A1" in f for f in analysis.confirmed_facts)
    assert any("500 Internal Server Error" in f for f in analysis.confirmed_facts)
    assert len(analysis.ai_hypotheses) >= 1


def test_self_healer_suggests_renamed_login_button_with_approval() -> None:
    obs = PageObservation(
        url="http://127.0.0.1/login",
        elements=[
            ObservedElement(
                ref="e3",
                tag="button",
                text="Sign In",
                accessible_name="Sign In",
                candidate_locators=['button:has-text("Sign In")'],
            )
        ],
    )
    suggestion = SelfHealer().suggest("Login", obs, preferred_tag="button")
    assert suggestion is not None
    assert suggestion.suggested_ref == "e3"
    assert suggestion.suggested_locator == 'button:has-text("Sign In")'
    assert suggestion.requires_human_approval is True
