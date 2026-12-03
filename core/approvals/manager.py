"""Per-action human approval manager (Section 22)."""

from __future__ import annotations

from typing import Callable
from uuid import uuid4

from core.models import ApprovalDecision, ApprovalRequest


class ApprovalManager:
    """Manages per-action approval requests with zero global bypass."""

    def __init__(
        self,
        callback: Callable[[ApprovalRequest], ApprovalDecision] | None = None,
    ) -> None:
        self._callback = callback
        self.records: list[dict[str, str]] = []

    def request_approval(
        self,
        proposed_action: str,
        target_application: str,
        target_element_or_endpoint: str,
        expected_effect: str,
        reason_for_action: str,
        potential_risk: str,
        affected_record: str = "",
    ) -> ApprovalDecision:
        req = ApprovalRequest(
            request_id=uuid4().hex[:10],
            proposed_action=proposed_action,
            target_application=target_application,
            target_element_or_endpoint=target_element_or_endpoint,
            expected_effect=expected_effect,
            reason_for_action=reason_for_action,
            potential_risk=potential_risk,
            affected_record=affected_record,
        )
        decision = self._callback(req) if self._callback is not None else ApprovalDecision.REJECT
        self.records.append(
            {
                "request_id": req.request_id,
                "action": proposed_action,
                "target": target_element_or_endpoint,
                "decision": decision.value,
            }
        )
        return decision
