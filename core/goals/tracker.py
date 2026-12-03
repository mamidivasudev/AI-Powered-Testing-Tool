"""Structured goal tracking and deterministic completion logic (Section 18)."""

from __future__ import annotations

from core.models import AssertionOutcome, Goal, GoalStatus


class GoalTracker:
    """Tracks mandatory test goals and decides when the objective is complete."""

    def __init__(self, goals: list[Goal]) -> None:
        self.goals: list[Goal] = list(goals)

    def get(self, goal_id: str) -> Goal | None:
        for g in self.goals:
            if g.goal_id == goal_id:
                return g
        return None

    def mark_in_progress(self, goal_id: str) -> None:
        if g := self.get(goal_id):
            if g.status == GoalStatus.PENDING:
                g.status = GoalStatus.IN_PROGRESS

    def complete_goal(self, goal_id: str, actual_result: str, evidence: str = "") -> None:
        if g := self.get(goal_id):
            g.status = GoalStatus.COMPLETED
            g.actual_result = actual_result
            g.assertion_status = "Passed"
            if evidence:
                g.evidence.append(evidence)

    def fail_goal(self, goal_id: str, actual_result: str, evidence: str = "") -> None:
        if g := self.get(goal_id):
            g.status = GoalStatus.FAILED
            g.actual_result = actual_result
            g.assertion_status = "Failed"
            if evidence:
                g.evidence.append(evidence)

    def block_goal(self, goal_id: str, reason: str) -> None:
        if g := self.get(goal_id):
            g.status = GoalStatus.BLOCKED
            g.actual_result = reason
            g.assertion_status = "Blocked"
            g.evidence.append(reason)

    def record_assertion_outcome(self, outcome: AssertionOutcome) -> None:
        """Link an assertion outcome to any matching goal and update its status."""
        for g in self.goals:
            if g.assertion and g.assertion.assertion_id == outcome.assertion_id:
                if outcome.passed:
                    self.complete_goal(g.goal_id, outcome.actual_value, outcome.evidence)
                else:
                    self.fail_goal(g.goal_id, outcome.actual_value, outcome.evidence)

    def all_mandatory_completed(self) -> bool:
        """Return True only when all non-skipped goals are Completed."""
        mandatory = [g for g in self.goals if g.status != GoalStatus.SKIPPED]
        return bool(mandatory) and all(g.status == GoalStatus.COMPLETED for g in mandatory)

    def has_failed(self) -> bool:
        return any(g.status == GoalStatus.FAILED for g in self.goals)

    def has_blocked(self) -> bool:
        return any(g.status == GoalStatus.BLOCKED for g in self.goals)

    def summary_for_ai(self) -> list[dict[str, str]]:
        """Concise goal state for AI context so completed goals are not repeated."""
        return [
            {
                "goal_id": g.goal_id,
                "description": g.description,
                "expected_result": g.expected_result,
                "status": g.status.value,
            }
            for g in self.goals
        ]
