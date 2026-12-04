"""Tests for modal-first DOM observation and AI sub-goal decomposition."""

from __future__ import annotations

from unittest.mock import MagicMock

from config.settings import ExecutionConfig
from core.browser.engine import BrowserEngine
from core.observation.dom_observer import DOMObserver
from core.planner.planner import TestPlanner


def test_modal_first_dom_observation_hides_background_elements() -> None:
    browser = BrowserEngine(config=ExecutionConfig(headless=True))
    observer = DOMObserver()
    try:
        browser.start()
        browser.page.set_content(
            """
            <button id="bg-btn">Background Action</button>
            <div role="dialog" aria-modal="true" style="position:fixed;inset:0;background:#fff;">
              <h2>Pause seller?</h2>
              <button id="confirm-btn">Yes, pause</button>
              <button id="cancel-btn">No</button>
            </div>
            """
        )
        obs = observer.observe(browser.page)
        texts = [el.text for el in obs.elements]
        assert "Yes, pause" in texts
        assert "No" in texts
        assert "Background Action" not in texts
        assert "[ACTIVE MODAL DIALOG]" in obs.visible_text_excerpt
    finally:
        browser.close()


def test_ai_planner_decomposes_plain_english_when_expected_blank() -> None:
    mock_ollama = MagicMock()
    mock_ollama.chat_json.return_value = {
        "steps": ["Log in", "Open Sellers", "Pause active sellers", "Sign out"],
        "final_expected_text": "Login",
    }
    plan = TestPlanner().build_plan_with_ai(
        objective="login using username password, navigate to sellers, inactive all users, logout",
        url="https://example.com/admin",
        expected_results=[],
        ollama_client=mock_ollama,
    )
    assert len(plan.goals) == 5
    assert plan.goals[0].description == "Log in"
    assert plan.goals[-1].expected_result == "Login"
    assert plan.goals[-1].assertion is not None
