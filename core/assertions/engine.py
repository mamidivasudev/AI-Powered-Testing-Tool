"""Deterministic assertion verification engine (Section 20 + Milestone 1)."""

from __future__ import annotations

import re
import time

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
        timeout_ms = max(500, int(spec.timeout_ms or 3000))
        obs_wait_ms = max(0, int(spec.observation_wait_ms or 0))

        def _out(passed: bool, expected: str, actual: str, evidence: str) -> AssertionOutcome:
            return AssertionOutcome(
                assertion_id=spec.assertion_id,
                passed=passed,
                expected_value=expected,
                actual_value=actual,
                evidence=evidence,
                hard=spec.hard,
                step_id=spec.step_id,
            )

        try:
            if atype in (AssertionType.URL_MATCH, AssertionType.URL_EQUALS):
                actual = page.url
                act_norm = _normalize(actual, spec.normalize_whitespace, spec.case_sensitive)
                passed = (act_norm == exp_norm) if atype == AssertionType.URL_EQUALS else (exp_norm in act_norm)
                return _out(passed, spec.expected_value, actual, f"Current URL is {actual}")

            if atype == AssertionType.TITLE_MATCH:
                actual = page.title()
                passed = exp_norm in _normalize(actual, spec.normalize_whitespace, spec.case_sensitive)
                return _out(passed, spec.expected_value, actual, f"Page title is '{actual}'")

            if atype in (
                AssertionType.TEXT_EXACT,
                AssertionType.TEXT_CONTAINS,
                AssertionType.TEXT_NOT_CONTAINS,
                AssertionType.TEXT_NOT_EQUALS,
                AssertionType.TEXT_REGEX,
            ):
                if atype == AssertionType.TEXT_NOT_CONTAINS and obs_wait_ms > 0:
                    time.sleep(obs_wait_ms / 1000.0)

                if locator_str:
                    loc = target.locator(locator_str).first
                    if loc.count() == 0 or not loc.is_visible():
                        if atype in (AssertionType.TEXT_NOT_CONTAINS, AssertionType.TEXT_NOT_EQUALS):
                            return _out(
                                True,
                                spec.expected_value,
                                "",
                                f"Target element '{locator_str}' is not visible; absent text confirmed",
                            )
                        return _out(
                            False,
                            spec.expected_value,
                            "",
                            f"Target element '{locator_str}' is not visible",
                        )
                    actual = loc.inner_text(timeout=timeout_ms)
                else:
                    actual = target.locator("body").inner_text(timeout=timeout_ms)

                act_norm = _normalize(actual, spec.normalize_whitespace, spec.case_sensitive)
                if atype == AssertionType.TEXT_EXACT:
                    passed = act_norm == exp_norm
                elif atype == AssertionType.TEXT_CONTAINS:
                    passed = exp_norm in act_norm
                elif atype == AssertionType.TEXT_NOT_CONTAINS:
                    passed = exp_norm not in act_norm
                elif atype == AssertionType.TEXT_NOT_EQUALS:
                    passed = act_norm != exp_norm
                else:
                    flags = 0 if spec.case_sensitive else re.IGNORECASE
                    passed = re.search(spec.expected_value, actual, flags=flags) is not None

                return _out(
                    passed,
                    spec.expected_value,
                    actual[:300],
                    f"Checked {atype.value} on {locator_str or 'body'}",
                )

            if not locator_str:
                return _out(False, spec.expected_value, "", "No target locator or element_ref resolved")

            loc = target.locator(locator_str)
            count = loc.count()

            if atype == AssertionType.ELEMENT_EXISTS:
                return _out(count > 0, "exists", f"count={count}", f"Locator '{locator_str}' count={count}")

            if atype == AssertionType.ELEMENT_ABSENT:
                if count == 0 and obs_wait_ms > 0:
                    time.sleep(obs_wait_ms / 1000.0)
                    count = loc.count()
                return _out(count == 0, "absent", f"count={count}", f"Locator '{locator_str}' count={count}")

            if atype == AssertionType.ELEMENT_HIDDEN:
                if count == 0:
                    if obs_wait_ms > 0:
                        time.sleep(obs_wait_ms / 1000.0)
                        count = loc.count()
                    if count == 0:
                        return _out(True, "hidden", "absent", f"Locator '{locator_str}' absent/hidden")
                vis = loc.first.is_visible()
                if not vis and obs_wait_ms > 0:
                    time.sleep(obs_wait_ms / 1000.0)
                    vis = loc.first.is_visible()
                return _out(
                    not vis,
                    "hidden",
                    "visible" if vis else "hidden",
                    f"Hidden check of '{locator_str}'",
                )

            if count == 0:
                return _out(
                    False,
                    spec.expected_value,
                    "not found",
                    f"Locator '{locator_str}' matched 0 elements",
                )

            first = loc.first
            if atype == AssertionType.ELEMENT_VISIBLE:
                vis = first.is_visible()
                return _out(
                    vis,
                    "visible",
                    "visible" if vis else "hidden",
                    f"Visibility of '{locator_str}'",
                )
            if atype == AssertionType.ELEMENT_ENABLED:
                en = first.is_enabled()
                return _out(
                    en,
                    "enabled",
                    "enabled" if en else "disabled",
                    f"Enabled state of '{locator_str}'",
                )
            if atype == AssertionType.ELEMENT_DISABLED:
                en = first.is_enabled()
                return _out(
                    not en,
                    "disabled",
                    "enabled" if en else "disabled",
                    f"Disabled state of '{locator_str}'",
                )
            if atype == AssertionType.INPUT_VALUE:
                val = first.input_value(timeout=timeout_ms)
                val_norm = _normalize(val, spec.normalize_whitespace, spec.case_sensitive)
                return _out(val_norm == exp_norm, spec.expected_value, val, f"Input value of '{locator_str}'")

            return _out(False, spec.expected_value, "", f"Unsupported assertion type: {atype}")
        except Exception as exc:  # noqa: BLE001
            return _out(False, spec.expected_value, "", f"Assertion error: {exc}")
