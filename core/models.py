"""Pydantic data models for RecordOnce AI execution, goals, assertions, and tools."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class ExecutionStatus(str, Enum):
    """Standardized execution statuses (Section 33)."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    APPROVAL_REQUIRED = "APPROVAL REQUIRED"
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    INCOMPLETE = "INCOMPLETE"
    ERROR = "ERROR"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"
    REVIEW_REQUIRED = "REVIEW REQUIRED"


class GoalStatus(str, Enum):
    """Structured goal statuses (Section 18)."""

    PENDING = "Pending"
    IN_PROGRESS = "In progress"
    COMPLETED = "Completed"
    FAILED = "Failed"
    BLOCKED = "Blocked"
    SKIPPED = "Skipped"


class AssertionType(str, Enum):
    """Supported deterministic assertion types (Section 20)."""

    TEXT_EXACT = "text_exact"
    TEXT_CONTAINS = "text_contains"
    ELEMENT_VISIBLE = "element_visible"
    ELEMENT_EXISTS = "element_exists"
    ELEMENT_ABSENT = "element_absent"
    ELEMENT_ENABLED = "element_enabled"
    ELEMENT_DISABLED = "element_disabled"
    URL_MATCH = "url_match"
    TITLE_MATCH = "title_match"
    INPUT_VALUE = "input_value"


class ObservedElement(BaseModel):
    """Compact structured representation of an interactive/visible DOM element."""

    ref: str
    tag: str
    role: str = ""
    accessible_name: str = ""
    label: str = ""
    placeholder: str = ""
    input_type: str = ""
    text: str = ""
    value: str = ""
    enabled: bool = True
    visible: bool = True
    attributes: dict[str, str] = Field(default_factory=dict)
    candidate_locators: list[str] = Field(default_factory=list)


class PageObservation(BaseModel):
    """Snapshot of the current webpage state."""

    url: str
    title: str = ""
    elements: list[ObservedElement] = Field(default_factory=list)
    visible_text_excerpt: str = ""
    console_errors: list[str] = Field(default_factory=list)
    failed_requests: list[str] = Field(default_factory=list)
    fingerprint: str = ""
    timestamp: float = 0.0


class AssertionSpec(BaseModel):
    """Deterministic assertion specification."""

    assertion_id: str
    assertion_type: AssertionType
    target_ref: str | None = None
    target_locator: str | None = None
    expected_value: str = ""
    case_sensitive: bool = True
    normalize_whitespace: bool = True


class AssertionOutcome(BaseModel):
    """Result of executing a deterministic assertion."""

    assertion_id: str
    passed: bool
    expected_value: str
    actual_value: str = ""
    evidence: str = ""


class Goal(BaseModel):
    """Structured test goal tracked across the execution lifecycle."""

    goal_id: str
    description: str
    required_action_or_evidence: str = ""
    expected_result: str = ""
    actual_result: str = ""
    assertion_status: str = "Pending"
    status: GoalStatus = GoalStatus.PENDING
    evidence: list[str] = Field(default_factory=list)
    assertion: AssertionSpec | None = None


class TestPlan(BaseModel):
    """Structured plan generated from natural language instructions."""

    __test__ = False  # not a pytest test class

    objective: str
    preconditions: list[str] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)
    expected_results: list[str] = Field(default_factory=list)
    goals: list[Goal] = Field(default_factory=list)
    permitted_operations: list[str] = Field(default_factory=list)
    potential_risks: list[str] = Field(default_factory=list)
    completion_criteria: str = ""


class ToolCallRequest(BaseModel):
    """Validated AI tool request."""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    reasoning: str = ""


class ToolExecutionResult(BaseModel):
    """Structured outcome of a controlled tool execution."""

    tool_name: str
    success: bool
    blocked: bool = False
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    duration_ms: float = 0.0


class ApprovalDecision(str, Enum):
    """Per-action human approval decisions (Section 22)."""

    APPROVE_ONCE = "APPROVE_ONCE"
    REJECT = "REJECT"
    STOP = "STOP"


class ApprovalRequest(BaseModel):
    """Details presented to a human reviewer before a sensitive action."""

    request_id: str
    proposed_action: str
    target_application: str
    target_element_or_endpoint: str
    expected_effect: str
    reason_for_action: str
    potential_risk: str
    affected_record: str = ""


class ExecutionStepRecord(BaseModel):
    """Single step in the execution audit trail."""

    step_number: int
    phase: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result_summary: str
    status: str
    url: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


class ExecutionReport(BaseModel):
    """Complete execution report."""

    run_id: str
    objective: str
    url: str
    status: ExecutionStatus
    started_at: str
    ended_at: str = ""
    duration_seconds: float = 0.0
    total_actions: int = 0
    ai_request_count: int = 0
    goals: list[Goal] = Field(default_factory=list)
    assertions: list[AssertionOutcome] = Field(default_factory=list)
    steps: list[ExecutionStepRecord] = Field(default_factory=list)
    safety_events: list[str] = Field(default_factory=list)
    intervention_events: list[dict[str, Any]] = Field(default_factory=list)
    console_errors: list[str] = Field(default_factory=list)
    failed_requests: list[str] = Field(default_factory=list)
    screenshots: list[str] = Field(default_factory=list)
    failure_analysis: dict[str, Any] | None = None
    dialogs: list[str] = Field(default_factory=list)
    trace_path: str = ""
    summary: str = ""
