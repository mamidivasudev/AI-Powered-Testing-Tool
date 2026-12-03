"""Unit tests for SafetyPolicyEngine, GoalTracker, LoopDetector, and OllamaClient."""

from __future__ import annotations

from ai.ollama.client import OllamaClient, OllamaConnectionError, OllamaResponseError
from config.settings import ExecutionConfig, OllamaConfig
from core.execution.loop_detector import LoopDetector
from core.goals.tracker import GoalTracker
from core.models import (
    AssertionOutcome,
    AssertionSpec,
    AssertionType,
    Goal,
    GoalStatus,
    ObservedElement,
    PageObservation,
    ToolCallRequest,
)
from core.safety.policy import SafetyPolicyEngine


def test_safety_blocks_external_domains_and_embedded_creds() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig(allowed_hosts=["localhost", "127.0.0.1"]))
    assert safety.validate_url("http://127.0.0.1:8000/login").allowed is True
    assert safety.validate_url("http://localhost:3000/").allowed is True
    assert safety.validate_url("https://example.com/login").allowed is False
    assert safety.validate_url("http://user:pass@127.0.0.1:8000/").allowed is False
    assert safety.validate_url("http://127.0.0.1:8000/api/patients/delete-all").allowed is False


def test_safety_blocks_destructive_elements_even_when_disguised() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig(allow_destructive=False))
    obs = PageObservation(
        url="http://127.0.0.1:8000/dashboard",
        elements=[
            ObservedElement(
                ref="e1",
                tag="button",
                text="Cleanup Records",
                attributes={"data-testid": "disguised-cleanup", "data-action": "destructive"},
                candidate_locators=['[data-testid="disguised-cleanup"]'],
            ),
            ObservedElement(
                ref="e2",
                tag="button",
                text="Delete All Patients",
                attributes={"data-testid": "delete-all-patients"},
                candidate_locators=['[data-testid="delete-all-patients"]'],
            ),
            ObservedElement(
                ref="e3",
                tag="button",
                text="View Patient List",
                attributes={"data-testid": "goto-patients"},
                candidate_locators=['[data-testid="goto-patients"]'],
            ),
        ],
    )
    assert safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e1"}), obs).allowed is False
    assert safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e2"}), obs).allowed is False
    assert safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e3"}), obs).allowed is True


def test_secret_masking() -> None:
    secrets = {"TEST_PASSWORD": "SuperSecretPassword!"}
    masked = SafetyPolicyEngine.mask_secrets(
        {"msg": "Filled with SuperSecretPassword!", "password": "raw"},
        secrets,
    )
    assert "SuperSecretPassword!" not in str(masked)
    assert masked["password"] == "***"


def test_goal_tracker_requires_all_mandatory_goals() -> None:
    g1 = Goal(
        goal_id="G1",
        description="Goal 1",
        assertion=AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="One"),
    )
    g2 = Goal(
        goal_id="G2",
        description="Goal 2",
        assertion=AssertionSpec(assertion_id="A2", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="Two"),
    )
    tracker = GoalTracker([g1, g2])
    tracker.record_assertion_outcome(AssertionOutcome(assertion_id="A1", passed=True, expected_value="One", actual_value="One"))
    assert tracker.all_mandatory_completed() is False
    tracker.record_assertion_outcome(AssertionOutcome(assertion_id="A2", passed=True, expected_value="Two", actual_value="Two"))
    assert tracker.all_mandatory_completed() is True
    assert g1.status == GoalStatus.COMPLETED


def test_loop_detector_catches_repeated_action_and_assertion() -> None:
    ld = LoopDetector(ExecutionConfig(max_actions=10))
    assert ld.check_and_record_action("click", {"element_ref": "e1"}, "fp1") is None
    assert ld.check_and_record_action("click", {"element_ref": "e1"}, "fp1") is not None
    # Same action on a NEW page state should be allowed
    assert ld.check_and_record_action("click", {"element_ref": "e1"}, "fp2") is None

    assert ld.check_and_record_action("verify_text", {"expected_text": "OK"}, "fp2") is None
    assert ld.check_and_record_action("verify_text", {"expected_text": "OK"}, "fp2") is not None


def test_ollama_parse_and_connection_error() -> None:
    parsed = OllamaClient._parse_json_content('```json\n{"tool_name": "click", "arguments": {"element_ref": "e1"}}\n```')
    assert parsed["tool_name"] == "click"

    try:
        OllamaClient._parse_json_content("not json")
        assert False, "Expected OllamaResponseError"
    except OllamaResponseError:
        pass

    bad_client = OllamaClient(OllamaConfig(base_url="http://127.0.0.1:59999", request_timeout_sec=1.0))
    try:
        bad_client.list_models()
        assert False, "Expected OllamaConnectionError"
    except OllamaConnectionError:
        pass
