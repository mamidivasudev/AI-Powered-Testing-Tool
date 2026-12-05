"""Pydantic data models for RecordOnce AI execution, goals, assertions, and tools."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import uuid4
from pydantic import BaseModel, Field


class ExecutionStatus(str, Enum):
    """Standardized execution statuses (Section 33)."""

    NOT_RUN = "NOT RUN"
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
    TEXT_NOT_CONTAINS = "text_not_contains"
    TEXT_NOT_EQUALS = "text_not_equals"
    TEXT_REGEX = "text_regex"
    ELEMENT_VISIBLE = "element_visible"
    ELEMENT_HIDDEN = "element_hidden"
    ELEMENT_EXISTS = "element_exists"
    ELEMENT_ABSENT = "element_absent"
    ELEMENT_ENABLED = "element_enabled"
    ELEMENT_DISABLED = "element_disabled"
    URL_MATCH = "url_match"
    URL_EQUALS = "url_equals"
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
    enabled: bool = True
    hard: bool = True
    step_id: str | None = None
    step_index: int | None = None
    timeout_ms: int = 3000
    observation_wait_ms: int = 400


class AssertionOutcome(BaseModel):
    """Result of executing a deterministic assertion."""

    assertion_id: str
    passed: bool
    expected_value: str
    actual_value: str = ""
    evidence: str = ""
    hard: bool = True
    step_id: str | None = None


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


class RecordedLocator(BaseModel):
    """Ranked locator candidate for deterministic replay."""

    strategy: Literal["testid", "role", "id", "name", "placeholder", "label", "text", "css"]
    value: str
    role: str = ""
    name: str = ""


class RecordedStep(BaseModel):
    """Single recorded browser step with element fingerprint and secret-safe value."""

    step_id: str = Field(default_factory=lambda: uuid4().hex[:8])
    index: int
    action: Literal[
        "navigate",
        "click",
        "double_click",
        "right_click",
        "fill",
        "clear_input",
        "select_option",
        "check",
        "uncheck",
        "press_key",
        "hover",
        "scroll",
        "wait_for_element",
        "wait_for_text",
        "wait_for_url",
        "switch_tab",
        "switch_frame",
        "take_screenshot",
        "extract_value",
        "set_variable",
    ]
    locators: list[RecordedLocator] = Field(default_factory=list)
    value: str = ""
    url_before: str = ""
    url_after: str = ""
    element_fingerprint: dict[str, Any] = Field(default_factory=dict)
    wait_after: Literal["none", "load", "network_idle", "url_change", "text"] = "load"
    wait_text: str = ""
    sensitive: bool = False
    enabled: bool = True
    comment: str = ""
    is_cleanup: bool = False
    variable_name: str = ""
    source: Literal["ai", "manual", "builder", "keyword"] = "ai"


class RecordingStats(BaseModel):
    """Replay execution statistics for a Recording."""

    success_count: int = 0
    failure_count: int = 0
    last_replay_status: str = ""
    last_replay_at: str = ""


class Recording(BaseModel):
    """Versioned, secret-free recording of steps and assertions."""

    id: int | None = None
    test_case_id: int | None = None
    version: int = 1
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    source: Literal["ai", "manual", "builder", "keyword"] = "ai"
    base_url: str = ""
    steps: list[RecordedStep] = Field(default_factory=list)
    assertions: list[AssertionSpec] = Field(default_factory=list)
    placeholders: list[str] = Field(default_factory=list)
    needs_update: bool = False
    stats: RecordingStats = Field(default_factory=RecordingStats)


class ExecutionStepRecord(BaseModel):
    """Single step in the execution audit trail."""

    step_number: int
    phase: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result_summary: str
    status: str
    source: Literal["ai", "replay", "healed", "manual"] = "ai"
    url: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


class ExecutionReport(BaseModel):
    """Complete execution report."""

    run_id: str
    project_name: str = ""
    test_case_id: int | None = None
    test_case_name: str = ""
    test_case_version: int | None = None
    recording_version: int | None = None
    suite_id: int | None = None
    build_version: str = ""
    environment_name: str = ""
    browser: str = "chromium"
    ai_model: str = ""
    preconditions: str = ""
    masked_test_data: dict[str, Any] = Field(default_factory=dict)
    objective: str
    url: str
    status: ExecutionStatus
    mode: Literal["ai", "replay", "hybrid", "manual"] = "ai"
    recording_id: int | None = None
    recording: Recording | None = None
    replay_status: str = ""
    replay_notes: list[str] = Field(default_factory=list)
    healed_steps: list[int] = Field(default_factory=list)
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
    failure_category: str = ""
    failure_analysis: dict[str, Any] | None = None
    dialogs: list[str] = Field(default_factory=list)
    trace_path: str = ""
    summary: str = ""
