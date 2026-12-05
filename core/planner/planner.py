"""Natural language to structured TestPlan converter (Section 12)."""

from __future__ import annotations

import json
from typing import Any

from core.models import AssertionSpec, AssertionType, Goal, TestPlan


def _spec_from_expected(assertion_id: str, expected: str) -> AssertionSpec:
    """Expected-result syntax: plain text -> body text contains; prefixes select specific assertions:
    `url:`, `url_equals:`, `title:`, `text:`, `not_contains:`, `absent_text:`, `!:`, `not_equals:`, `regex:`."""
    low = expected.lower()
    if low.startswith("url_equals:"):
        return AssertionSpec(
            assertion_id=assertion_id, assertion_type=AssertionType.URL_EQUALS, expected_value=expected[11:].strip()
        )
    if low.startswith("url:"):
        return AssertionSpec(
            assertion_id=assertion_id, assertion_type=AssertionType.URL_MATCH, expected_value=expected[4:].strip()
        )
    if low.startswith("title:"):
        return AssertionSpec(
            assertion_id=assertion_id, assertion_type=AssertionType.TITLE_MATCH, expected_value=expected[6:].strip()
        )
    if low.startswith("not_contains:"):
        return AssertionSpec(
            assertion_id=assertion_id,
            assertion_type=AssertionType.TEXT_NOT_CONTAINS,
            expected_value=expected[13:].strip(),
        )
    if low.startswith("absent_text:"):
        return AssertionSpec(
            assertion_id=assertion_id,
            assertion_type=AssertionType.TEXT_NOT_CONTAINS,
            expected_value=expected[12:].strip(),
        )
    if low.startswith("!:"):
        return AssertionSpec(
            assertion_id=assertion_id,
            assertion_type=AssertionType.TEXT_NOT_CONTAINS,
            expected_value=expected[2:].strip(),
        )
    if low.startswith("not_equals:"):
        return AssertionSpec(
            assertion_id=assertion_id,
            assertion_type=AssertionType.TEXT_NOT_EQUALS,
            expected_value=expected[11:].strip(),
        )
    if low.startswith("regex:"):
        return AssertionSpec(
            assertion_id=assertion_id, assertion_type=AssertionType.TEXT_REGEX, expected_value=expected[6:].strip()
        )
    if low.startswith("text:"):
        expected = expected[5:].strip()
    return AssertionSpec(
        assertion_id=assertion_id, assertion_type=AssertionType.TEXT_CONTAINS, expected_value=expected
    )


class TestPlanner:
    """Builds a structured, immutable-assertion TestPlan from user inputs."""

    __test__ = False  # not a pytest test class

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
            assertion = _spec_from_expected(f"A{idx}", exp)
            goals.append(
                Goal(
                    goal_id=f"G{idx}",
                    description=f"Verify expected outcome: {exp}",
                    required_action_or_evidence=f"Expected outcome satisfied: '{exp}'",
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

    def build_plan_with_ai(
        self,
        objective: str,
        url: str,
        expected_results: list[str],
        ollama_client: Any,
    ) -> TestPlan:
        """Decompose plain-English instructions into ordered sub-goals when expected_results is empty."""
        cleaned_expected = [e.strip() for e in expected_results if e and e.strip()]
        if cleaned_expected:
            return self.build_plan(objective, url, cleaned_expected)

        try:
            raw = ollama_client.chat_json(
                [
                    {
                        "role": "system",
                        "content": (
                            "You are a QA Test Planner. Convert the natural-language test instruction into "
                            'a JSON object with keys: "steps" (list of 2-6 short imperative step strings) '
                            'and "final_expected_text" (one short visible text expected at the end, or "").'
                        ),
                    },
                    {"role": "user", "content": json.dumps({"url": url, "instruction": objective})},
                ]
            )
        except Exception:  # noqa: BLE001
            return self.build_plan(objective, url, [])

        steps = [str(s).strip() for s in raw.get("steps", []) if str(s).strip()]
        final_exp = str(raw.get("final_expected_text", "")).strip()

        goals: list[Goal] = []
        for idx, step_desc in enumerate(steps, start=1):
            goals.append(
                Goal(
                    goal_id=f"G{idx}",
                    description=step_desc,
                    required_action_or_evidence=f"Complete step: {step_desc}",
                    expected_result="",
                    assertion=None,
                )
            )
        if final_exp:
            goals.append(
                Goal(
                    goal_id=f"G{len(goals) + 1}",
                    description=f"Verify final outcome: {final_exp}",
                    required_action_or_evidence=f"Visible text contains '{final_exp}'",
                    expected_result=final_exp,
                    assertion=AssertionSpec(
                        assertion_id=f"A{len(goals) + 1}",
                        assertion_type=AssertionType.TEXT_CONTAINS,
                        expected_value=final_exp,
                    ),
                )
            )

        return TestPlan(
            objective=objective.strip(),
            preconditions=[f"Target URL {url} is accessible and authorized"],
            required_inputs=["Synthetic test data / credential references"],
            expected_results=[final_exp] if final_exp else [],
            goals=goals,
            permitted_operations=["navigate", "inspect_page", "fill", "click", "select_option", "verify_text"],
            potential_risks=["Unauthorized domain navigation", "Unapproved destructive action"],
            completion_criteria="All planned sub-goals and final verification complete.",
        )
