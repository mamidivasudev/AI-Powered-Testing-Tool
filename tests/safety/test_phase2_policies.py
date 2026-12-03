"""Phase 2 safety, endpoint policy, and human approval tests."""

from __future__ import annotations

from config.settings import ExecutionConfig
from core.approvals.manager import ApprovalManager
from core.models import ApprovalDecision, ApprovalRequest, ObservedElement, PageObservation, ToolCallRequest
from core.safety.policy import SafetyPolicyEngine


def test_wildcard_and_asset_host_separation() -> None:
    cfg = ExecutionConfig(
        allowed_hosts=["*.qa.local", "127.0.0.1"],
        allowed_asset_hosts=["cdn.assets.local"],
    )
    safety = SafetyPolicyEngine(cfg)

    assert safety.validate_network_request("https://app.qa.local/home", "GET", is_navigation=True).allowed is True
    assert safety.validate_network_request("https://cdn.assets.local/app.js", "GET", is_navigation=False).allowed is True
    # Asset-only host MUST NOT be allowed as a navigation target
    assert safety.validate_network_request("https://cdn.assets.local/login", "GET", is_navigation=True).allowed is False


def test_endpoint_method_and_path_policy() -> None:
    safety = SafetyPolicyEngine(ExecutionConfig(allowed_hosts=["127.0.0.1"]))
    assert safety.validate_network_request("http://127.0.0.1:8000/api/patients", "GET", is_navigation=False).allowed is True
    assert safety.validate_network_request("http://127.0.0.1:8000/api/patients/1", "DELETE", is_navigation=False).allowed is False
    assert safety.validate_network_request("http://127.0.0.1:8000/api/patients/delete", "POST", is_navigation=False).allowed is False


def test_sensitive_action_requires_per_action_approval() -> None:
    cfg = ExecutionConfig(require_approval_for_sensitive=True)
    safety = SafetyPolicyEngine(cfg)
    obs = PageObservation(
        url="http://127.0.0.1:8000/patients/register",
        elements=[
            ObservedElement(
                ref="e1",
                tag="button",
                text="Register Patient",
                attributes={"type": "submit", "data-testid": "register-submit"},
                candidate_locators=['[data-testid="register-submit"]'],
            )
        ],
    )
    decision = safety.validate_tool_call(ToolCallRequest(tool_name="click", arguments={"element_ref": "e1"}), obs)
    assert decision.allowed is True
    assert decision.requires_approval is True

    # Without a callback, ApprovalManager rejects by default
    no_cb_mgr = ApprovalManager(None)
    assert (
        no_cb_mgr.request_approval("click", obs.url, "e1", "Submit form", "Test", "Modifies state")
        == ApprovalDecision.REJECT
    )

    seen_ids: list[str] = []

    def approve_once_cb(req: ApprovalRequest) -> ApprovalDecision:
        seen_ids.append(req.request_id)
        return ApprovalDecision.APPROVE_ONCE

    mgr = ApprovalManager(approve_once_cb)
    assert mgr.request_approval("click", obs.url, "e1", "Submit", "Test", "Risk") == ApprovalDecision.APPROVE_ONCE
    assert mgr.request_approval("click", obs.url, "e1", "Submit", "Test", "Risk") == ApprovalDecision.APPROVE_ONCE
    assert len(seen_ids) == 2 and seen_ids[0] != seen_ids[1]
