"""Natural language to structured TestPlan converter (Section 12)."""

from __future__ import annotations

from core.models import AssertionSpec, AssertionType, Goal, TestPlan


class TestPlanner:
    """Builds a structured, immutable-assertion TestPlan from user inputs."""

    def build_plan(
        self,
        objective: str,
        url: str,
        expected_results: list[str],
        permitted_operations: list[str] | None = None,
    ) -> TestPlan:
        """Create a structured TestPlan preserving exact user-specified expected results."""
        cleaned_expected = [e.strip() for e in expected_results if e and e.strip()]
        goals: list[Goal] = []
        for idx, exp in enumerate(cleaned_expected, start=1):
            assertion = AssertionSpec(
                assertion_id=f"A{idx}",
                assertion_type=AssertionType.TEXT_CONTAINS,
                expected_value=exp,
            )
            goals.append(
                Goal(
                    goal_id=f"G{idx}",
                    description=f"Verify expected outcome: {exp}",
                    required_action_or_evidence=f"Visible text contains '{exp}'",
                    expected_result=exp,
                    assertion=assertion,
                )
            )
        return TestPlan(
            objective=objective.strip(),
            preconditions=[f"Target URL {url} is accessible and authorized"],
            required_inputs=["Synthetic test data / credential references"],
            expected_results=cleaned_expected,
            goals=goals,
            permitted_operations=permitted_operations
            or ["navigate", "inspect_page", "fill", "click", "select_option", "verify_text"],
            potential_risks=["Unauthorized domain navigation", "Unapproved destructive action"],
            completion_criteria="All mandatory goals and deterministic assertions pass.",
        )
