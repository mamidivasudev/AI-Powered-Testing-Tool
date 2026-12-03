"""Deterministic assertion verification engine (Section 20)."""

from __future__ import annotations

from core.browser.engine import BrowserEngine
from core.models import AssertionOutcome, AssertionSpec, AssertionType, PageObservation


def _normalize(text: str, normalize_ws: bool, case_sensitive: bool) -> str:
    out = " ".join(text.split()) if normalize_ws else text
    return out if case_sensitive else out.lower()


class AssertionEngine:
    """Executes deterministic assertions against the live page and observation."""

    def evaluate(
        self,
        spec: AssertionSpec,
        browser: BrowserEngine,
        observation: PageObservation,
    ) -> AssertionOutcome:
        page = browser.page
        target = browser.active_target
        locator_str = spec.target_locator
        if not locator_str and spec.target_ref:
            for el in observation.elements:
                if el.ref == spec.target_ref and el.candidate_locators:
                    locator_str = el.candidate_locators[0]
                    break

        atype = spec.assertion_type
        exp_norm = _normalize(spec.expected_value, spec.normalize_whitespace, spec.case_sensitive)

        try:
            if atype == AssertionType.URL_MATCH:
                actual = page.url
                passed = exp_norm in _normalize(actual, spec.normalize_whitespace, spec.case_sensitive)
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=passed,
                    expected_value=spec.expected_value,
                    actual_value=actual,
                    evidence=f"Current URL is {actual}",
                )

            if atype == AssertionType.TITLE_MATCH:
                actual = page.title()
                passed = exp_norm in _normalize(actual, spec.normalize_whitespace, spec.case_sensitive)
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=passed,
                    expected_value=spec.expected_value,
                    actual_value=actual,
                    evidence=f"Page title is '{actual}'",
                )

            if atype in (AssertionType.TEXT_EXACT, AssertionType.TEXT_CONTAINS):
                if locator_str:
                    loc = target.locator(locator_str).first
                    if loc.count() == 0 or not loc.is_visible():
                        return AssertionOutcome(
                            assertion_id=spec.assertion_id,
                            passed=False,
                            expected_value=spec.expected_value,
                            actual_value="",
                            evidence=f"Target element '{locator_str}' is not visible",
                        )
                    actual = loc.inner_text(timeout=3000)
                else:
                    actual = target.locator("body").inner_text(timeout=3000)
                act_norm = _normalize(actual, spec.normalize_whitespace, spec.case_sensitive)
                passed = (act_norm == exp_norm) if atype == AssertionType.TEXT_EXACT else (exp_norm in act_norm)
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=passed,
                    expected_value=spec.expected_value,
                    actual_value=actual[:300],
                    evidence=f"Checked {atype.value} on {locator_str or 'body'}",
                )

            if not locator_str:
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=False,
                    expected_value=spec.expected_value,
                    actual_value="",
                    evidence="No target locator or element_ref resolved",
                )

            loc = target.locator(locator_str)
            count = loc.count()

            if atype == AssertionType.ELEMENT_EXISTS:
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=count > 0,
                    expected_value="exists",
                    actual_value=f"count={count}",
                    evidence=f"Locator '{locator_str}' count={count}",
                )

            if atype == AssertionType.ELEMENT_ABSENT:
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=count == 0,
                    expected_value="absent",
                    actual_value=f"count={count}",
                    evidence=f"Locator '{locator_str}' count={count}",
                )

            if count == 0:
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=False,
                    expected_value=spec.expected_value,
                    actual_value="not found",
                    evidence=f"Locator '{locator_str}' matched 0 elements",
                )

            first = loc.first
            if atype == AssertionType.ELEMENT_VISIBLE:
                vis = first.is_visible()
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=vis,
                    expected_value="visible",
                    actual_value="visible" if vis else "hidden",
                    evidence=f"Visibility of '{locator_str}'",
                )
            if atype == AssertionType.ELEMENT_ENABLED:
                en = first.is_enabled()
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=en,
                    expected_value="enabled",
                    actual_value="enabled" if en else "disabled",
                    evidence=f"Enabled state of '{locator_str}'",
                )
            if atype == AssertionType.ELEMENT_DISABLED:
                en = first.is_enabled()
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=not en,
                    expected_value="disabled",
                    actual_value="enabled" if en else "disabled",
                    evidence=f"Disabled state of '{locator_str}'",
                )
            if atype == AssertionType.INPUT_VALUE:
                val = first.input_value(timeout=3000)
                val_norm = _normalize(val, spec.normalize_whitespace, spec.case_sensitive)
                return AssertionOutcome(
                    assertion_id=spec.assertion_id,
                    passed=val_norm == exp_norm,
                    expected_value=spec.expected_value,
                    actual_value=val,
                    evidence=f"Input value of '{locator_str}'",
                )

            return AssertionOutcome(
                assertion_id=spec.assertion_id,
                passed=False,
                expected_value=spec.expected_value,
                actual_value="",
                evidence=f"Unsupported assertion type: {atype}",
            )
        except Exception as exc:  # noqa: BLE001
            return AssertionOutcome(
                assertion_id=spec.assertion_id,
                passed=False,
                expected_value=spec.expected_value,
                actual_value="",
                evidence=f"Assertion error: {exc}",
            )
