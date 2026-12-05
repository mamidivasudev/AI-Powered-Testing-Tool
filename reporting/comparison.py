"""Run comparison and failure classification utilities (Milestone 4)."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.models import ExecutionReport, ExecutionStatus


def classify_failure(report: ExecutionReport) -> str:
    """Classify a non-PASS execution into a standardized QA failure category."""
    if report.status == ExecutionStatus.PASS:
        return ""
    text = f"{report.summary} {' '.join(report.replay_notes)}".lower()
    if report.status == ExecutionStatus.BLOCKED or "blocked" in text:
        if "login" in text or "auth" in text or "otp" in text or "captcha" in text:
            return "Authentication issue"
        return "Environment issue"
    if "element not found" in text or "ambiguous locator" in text or "locator" in text:
        return "Automation locator failure"
    if "ollama" in text or "model" in text:
        return "AI execution issue"
    if report.failed_requests and report.status == ExecutionStatus.ERROR:
        return "Network issue"
    if report.status == ExecutionStatus.INCOMPLETE and not report.assertions:
        return "Assertion configuration issue"
    if report.status == ExecutionStatus.FAIL:
        return "Application defect"
    return "Unknown failure"


@dataclass
class RunComparison:
    """Comparison diff between a previous ExecutionReport and a current ExecutionReport."""

    prev_run_id: str
    curr_run_id: str
    prev_status: str
    curr_status: str
    classification: str
    newly_failed_assertions: list[str] = field(default_factory=list)
    newly_passed_assertions: list[str] = field(default_factory=list)
    changed_actual_values: list[str] = field(default_factory=list)
    duration_delta_sec: float = 0.0
    healing_diff: tuple[list[int], list[int]] = ([], [])
    new_console_errors: list[str] = field(default_factory=list)
    new_failed_requests: list[str] = field(default_factory=list)


def compare_runs(prev: ExecutionReport, curr: ExecutionReport) -> RunComparison:
    """Compare two ExecutionReports and classify stability / regression / fix."""
    ps, cs = prev.status.value, curr.status.value
    if ps == "PASS" and cs == "PASS":
        cls = "Stable (PASS -> PASS)"
    elif ps == "PASS" and cs == "FAIL":
        cls = "Potential regression (PASS -> FAIL)"
    elif ps == "FAIL" and cs == "PASS":
        cls = "Potential fix verified (FAIL -> PASS)"
    elif ps == "FAIL" and cs == "FAIL":
        cls = "Failure persists (FAIL -> FAIL)"
    else:
        cls = f"Status changed ({ps} -> {cs})"

    prev_map = {a.assertion_id: a for a in prev.assertions}
    curr_map = {a.assertion_id: a for a in curr.assertions}
    newly_failed: list[str] = []
    newly_passed: list[str] = []
    changed_vals: list[str] = []

    for aid, ca in curr_map.items():
        pa = prev_map.get(aid)
        if pa is not None:
            if pa.passed and not ca.passed:
                newly_failed.append(f"{aid}: {ca.expected_value}")
            elif not pa.passed and ca.passed:
                newly_passed.append(f"{aid}: {ca.expected_value}")
            if pa.actual_value != ca.actual_value:
                changed_vals.append(f"{aid}: '{pa.actual_value[:60]}' -> '{ca.actual_value[:60]}'")
        elif not ca.passed:
            newly_failed.append(f"{aid}: {ca.expected_value}")

    prev_cons = set(prev.console_errors)
    prev_reqs = set(prev.failed_requests)
    return RunComparison(
        prev_run_id=prev.run_id,
        curr_run_id=curr.run_id,
        prev_status=ps,
        curr_status=cs,
        classification=cls,
        newly_failed_assertions=newly_failed,
        newly_passed_assertions=newly_passed,
        changed_actual_values=changed_vals,
        duration_delta_sec=round(curr.duration_seconds - prev.duration_seconds, 2),
        healing_diff=(list(prev.healed_steps), list(curr.healed_steps)),
        new_console_errors=[e for e in curr.console_errors if e not in prev_cons],
        new_failed_requests=[r for r in curr.failed_requests if r not in prev_reqs],
    )
