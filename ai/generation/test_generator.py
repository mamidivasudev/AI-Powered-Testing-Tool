"""AI-assisted requirement-based test case generator (Milestone 6)."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field

from ai.provider import AIProvider


class GeneratedTestCase(BaseModel):
    """Draft test case generated from requirements (must be reviewed before approval)."""

    name: str
    test_type: str = "Positive"
    priority: str = "Medium"
    preconditions: str = ""
    instruction: str
    expected_results: str
    assumptions: list[str] = Field(default_factory=list)
    requires_review: bool = True
    lifecycle_status: str = "Draft"


class AITestCaseGenerator:
    """Generates positive, negative, boundary, and validation draft test cases."""

    def __init__(self, provider: AIProvider | None = None) -> None:
        self.provider = provider

    def generate_from_requirement(
        self,
        title: str,
        description: str = "",
        acceptance_criteria: str = "",
        url: str = "",
    ) -> list[GeneratedTestCase]:
        if self.provider is not None:
            try:
                resp: dict[str, Any] = self.provider.chat_json(
                    [
                        {
                            "role": "system",
                            "content": (
                                "Generate QA test cases as JSON: "
                                '{"cases":[{"name":"","test_type":"Positive|Negative|Boundary|Validation",'
                                '"priority":"High|Medium|Low","instruction":"","expected_results":"",'
                                '"assumptions":[]}]}'
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Title: {title}\nDescription: {description}\nAcceptance: {acceptance_criteria}\nURL: {url}",
                        },
                    ]
                )
                raw_cases = resp.get("cases", [])
                if isinstance(raw_cases, list) and raw_cases:
                    return [GeneratedTestCase.model_validate(c) for c in raw_cases]
            except Exception:  # noqa: BLE001
                pass

        # Deterministic structured fallback when offline
        base_exp = acceptance_criteria.strip() or title.strip()
        return [
            GeneratedTestCase(
                name=f"{title} - Positive Flow",
                test_type="Positive",
                priority="High",
                instruction=f"Execute valid workflow for: {title}. {description}".strip(),
                expected_results=base_exp,
                assumptions=["Generated deterministically offline; verify exact expected text."],
            ),
            GeneratedTestCase(
                name=f"{title} - Invalid / Negative Input",
                test_type="Negative",
                priority="High",
                instruction=f"Submit invalid or unauthorized input for: {title}",
                expected_results=f"not_contains:{base_exp}",
                assumptions=["Verify exact application validation message before approving."],
            ),
            GeneratedTestCase(
                name=f"{title} - Empty / Boundary Validation",
                test_type="Boundary",
                priority="Medium",
                instruction=f"Submit empty or boundary values for: {title}",
                expected_results="required",
                assumptions=["Adjust expected validation text to match UI."],
            ),
        ]
