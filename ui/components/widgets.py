"""Reusable card and Human Approval dialog widgets."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.approvals.intervention import InterventionOutcome, InterventionRequest
from core.models import ApprovalDecision, ApprovalRequest


def make_card(label_text: str = "", parent: QWidget | None = None) -> tuple[QFrame, QVBoxLayout]:
    """Create a styled rounded card frame with an optional muted header label."""
    card = QFrame(parent)
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(6)
    if label_text:
        lbl = QLabel(label_text)
        lbl.setObjectName("CardLabel")
        layout.addWidget(lbl)
    return card, layout


class ApprovalDialog(QDialog):
    """Per-action human approval modal (Section 22)."""

    def __init__(self, req: ApprovalRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Human Approval Required — RecordOnce AI")
        self.setMinimumWidth(520)
        self.decision = ApprovalDecision.REJECT

        root = QVBoxLayout(self)
        root.setSpacing(10)

        title = QLabel("Sensitive Action Requires Your Approval")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        details = [
            ("Proposed Action", req.proposed_action),
            ("Target Application", req.target_application),
            ("Target Element / Endpoint", req.target_element_or_endpoint),
            ("Expected Effect", req.expected_effect),
            ("Reason", req.reason_for_action),
            ("Potential Risk", req.potential_risk),
        ]
        if req.affected_record:
            details.append(("Affected Record", req.affected_record))

        for k, v in details:
            row = QLabel(f"<b>{k}:</b> {v}")
            row.setWordWrap(True)
            root.addWidget(row)

        btn_row = QHBoxLayout()
        approve_btn = QPushButton("Approve Once")
        approve_btn.setObjectName("PrimaryButton")
        reject_btn = QPushButton("Reject")
        reject_btn.setObjectName("SecondaryButton")
        stop_btn = QPushButton("Stop Execution")
        stop_btn.setObjectName("DangerButton")

        approve_btn.clicked.connect(lambda: self._choose(ApprovalDecision.APPROVE_ONCE))
        reject_btn.clicked.connect(lambda: self._choose(ApprovalDecision.REJECT))
        stop_btn.clicked.connect(lambda: self._choose(ApprovalDecision.STOP))

        btn_row.addWidget(approve_btn)
        btn_row.addWidget(reject_btn)
        btn_row.addWidget(stop_btn)
        root.addLayout(btn_row)

    def _choose(self, decision: ApprovalDecision) -> None:
        self.decision = decision
        self.accept()


class InterventionDialog(QDialog):
    """Modal notifying the user to complete CAPTCHA / OTP / MFA in the controlled browser."""

    def __init__(self, req: InterventionRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Human Intervention Required ({req.intervention_type.value})")
        self.setMinimumWidth(520)
        self.outcome = InterventionOutcome.CANCELLED

        root = QVBoxLayout(self)
        root.setSpacing(10)

        title = QLabel(f"Manual Verification Required: {req.intervention_type.value}")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        msg = QLabel(
            f"<b>URL:</b> {req.url}<br>"
            f"<b>Details:</b> {req.reason}<br><br>"
            "Please complete the verification directly in the controlled Chromium browser window, "
            "then click <b>Resume After Verification</b>."
        )
        msg.setWordWrap(True)
        root.addWidget(msg)

        btn_row = QHBoxLayout()
        resume_btn = QPushButton("Resume After Verification")
        resume_btn.setObjectName("PrimaryButton")
        cancel_btn = QPushButton("Cancel / Block")
        cancel_btn.setObjectName("DangerButton")

        resume_btn.clicked.connect(lambda: self._choose(InterventionOutcome.COMPLETED))
        cancel_btn.clicked.connect(lambda: self._choose(InterventionOutcome.CANCELLED))
        btn_row.addWidget(resume_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _choose(self, outcome: InterventionOutcome) -> None:
        self.outcome = outcome
        self.accept()
