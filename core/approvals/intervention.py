"""Reusable Human Intervention Manager for CAPTCHA, OTP/MFA, Manual Auth, and Approvals."""

from __future__ import annotations

from enum import Enum
from typing import Callable
from uuid import uuid4
from pydantic import BaseModel, Field


class InterventionType(str, Enum):
    CAPTCHA = "CAPTCHA"
    OTP_MFA = "OTP_MFA"
    MANUAL_AUTH = "MANUAL_AUTH"
    SENSITIVE_ACTION = "SENSITIVE_ACTION"


class InterventionOutcome(str, Enum):
    COMPLETED = "COMPLETED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"


class InterventionRequest(BaseModel):
    request_id: str
    intervention_type: InterventionType
    reason: str
    url: str
    details: str = ""
    timeout_sec: int = 120


class InterventionEvent(BaseModel):
    request_id: str
    intervention_type: InterventionType
    url: str
    details: str
    outcome: InterventionOutcome


class HumanInterventionManager:
    """Coordinates manual human completion in the controlled browser without bypassing security."""

    def __init__(
        self,
        callback: Callable[[InterventionRequest], InterventionOutcome] | None = None,
        default_timeout_sec: int = 120,
    ) -> None:
        self._callback = callback
        self.default_timeout_sec = default_timeout_sec
        self.events: list[InterventionEvent] = []

    def request_intervention(
        self,
        intervention_type: InterventionType,
        reason: str,
        url: str,
        details: str = "",
        timeout_sec: int | None = None,
    ) -> InterventionOutcome:
        req = InterventionRequest(
            request_id=uuid4().hex[:10],
            intervention_type=intervention_type,
            reason=reason,
            url=url,
            details=details,
            timeout_sec=timeout_sec or self.default_timeout_sec,
        )
        if self._callback is None:
            outcome = (
                InterventionOutcome.BLOCKED
                if intervention_type == InterventionType.CAPTCHA
                else InterventionOutcome.TIMED_OUT
            )
        else:
            outcome = self._callback(req)

        self.events.append(
            InterventionEvent(
                request_id=req.request_id,
                intervention_type=intervention_type,
                url=url,
                details=details or reason,
                outcome=outcome,
            )
        )
        return outcome
