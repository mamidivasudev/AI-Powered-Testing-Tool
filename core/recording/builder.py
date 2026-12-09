"""Pure, unit-testable RecordingBuilder for AI and manual recordings."""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import urlsplit

from core.models import (
    AssertionSpec,
    Goal,
    ObservedElement,
    RecordedLocator,
    RecordedStep,
    Recording,
)


RECORDABLE_ACTIONS = frozenset(
    {
        "navigate",
        "click",
        "fill",
        "select_option",
        "check",
        "uncheck",
        "press_key",
        "hover",
        "scroll",
        "wait_for_text",
        "switch_frame",
        "switch_tab",
    }
)

_PLACEHOLDER_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")

# A field that *behaves* like a password even when its type was flipped to "text" by a show-password toggle.
# Only technical identifiers (name/id/autocomplete) are used: human labels such as "Email to reset password" must not match.
_PASSWORD_HINT_RE = re.compile(r"(password|passwd|passcode|pwd)", re.IGNORECASE)


def is_password_like(
    input_type: str = "",
    *hints: str,
) -> bool:
    """True for type=password inputs and for fields whose technical name/id says 'password'."""
    if (input_type or "").lower() == "password":
        return True
    return any(h and _PASSWORD_HINT_RE.search(h) for h in hints)


def _classify_locator(loc: str, el: ObservedElement) -> RecordedLocator:
    if loc.startswith("[data-testid="):
        return RecordedLocator(strategy="testid", value=loc)
    if loc.startswith("role="):
        return RecordedLocator(
            strategy="role",
            value=loc,
            role=el.role,
            name=el.accessible_name,
        )
    if loc.startswith("#"):
        return RecordedLocator(strategy="id", value=loc)
    if '[name="' in loc:
        return RecordedLocator(strategy="name", value=loc)
    if '[placeholder="' in loc:
        return RecordedLocator(strategy="placeholder", value=loc)
    if ":has-text(" in loc:
        return RecordedLocator(strategy="text", value=loc)
    return RecordedLocator(strategy="css", value=loc)


def build_locators_from_element(el: ObservedElement | None) -> list[RecordedLocator]:
    """Convert ObservedElement candidate locators into up to 6 ranked RecordedLocators."""
    if el is None:
        return []
    out: list[RecordedLocator] = []
    seen: set[str] = set()
    for raw in el.candidate_locators:
        if raw in seen:
            continue
        seen.add(raw)
        out.append(_classify_locator(raw, el))
        if len(out) >= 6:
            break
    return out


def build_fingerprint(el: ObservedElement | None) -> dict[str, Any]:
    """Extract compact element fingerprint for replay verification."""
    if el is None:
        return {}
    return {
        "tag": el.tag,
        "role": el.role,
        "accessible_name": el.accessible_name,
        "text": (el.text or "")[:60],
        "input_type": el.input_type,
        "label": el.label,
        "placeholder": el.placeholder,
    }


def _url_path(url: str) -> str:
    if not url:
        return ""
    parsed = urlsplit(url)
    return parsed.path or "/"


class RecordingBuilder:
    """Collects successful state-changing steps and builds a secret-free Recording."""

    def __init__(
        self,
        base_url: str,
        source: Literal["ai", "manual"] = "ai",
        secrets: dict[str, str] | None = None,
        dataset_row: dict[str, Any] | None = None,
    ) -> None:
        self.base_url = base_url
        self.source = source
        self.secrets = dict(secrets or {})
        self.dataset_row = dict(dataset_row or {})
        self._steps: list[RecordedStep] = []

    def sanitize_value(self, raw_value: str, element: ObservedElement | None = None) -> str:
        """Replace real secrets or dataset values with {{PLACEHOLDER}} tokens."""
        if not raw_value:
            return ""
        is_pw = element is not None and is_password_like(
            element.input_type,
            element.attributes.get("name", ""),
            element.attributes.get("id", ""),
        )
        if is_pw:
            if _PLACEHOLDER_RE.fullmatch(raw_value.strip()):
                return raw_value.strip()
            return "{{TEST_PASSWORD}}"

        out = raw_value
        # Longest-first secret replacement so partial tails never survive
        for k, v in sorted(self.secrets.items(), key=lambda kv: len(kv[1]), reverse=True):
            if v and v in out:
                out = out.replace(v, f"{{{{{k}}}}}")

        for k, v in sorted(self.dataset_row.items(), key=lambda kv: len(str(kv[1])), reverse=True):
            sv = str(v)
            if sv and len(sv) >= 2 and sv in out:
                out = out.replace(sv, f"{{{{{k}}}}}")
        return out

    def record_step(
        self,
        action: str,
        element: ObservedElement | None = None,
        value: str = "",
        url_before: str = "",
        url_after: str = "",
        sensitive: bool = False,
        wait_after: Literal["none", "load", "network_idle", "url_change", "text"] = "load",
        wait_text: str = "",
        locators_override: list[RecordedLocator] | None = None,
    ) -> RecordedStep | None:
        """Append (or dedupe consecutive fill on same element) a recordable step."""
        if action not in RECORDABLE_ACTIONS:
            return None

        safe_val = self.sanitize_value(value, element) if action in ("fill", "select_option") else value
        if action == "navigate":
            # Mask any secret if somehow present
            safe_val = self.sanitize_value(value, None)

        locs = locators_override if locators_override is not None else build_locators_from_element(element)
        fp = build_fingerprint(element)
        after_path = _url_path(url_after)

        # Dedupe consecutive fill on the exact same element
        if (
            action == "fill"
            and self._steps
            and self._steps[-1].action == "fill"
            and self._steps[-1].locators
            and locs
            and self._steps[-1].locators[0].value == locs[0].value
        ):
            self._steps[-1].value = safe_val
            self._steps[-1].url_after = after_path
            return self._steps[-1]

        step = RecordedStep(
            index=len(self._steps) + 1,
            action=action,  # type: ignore[arg-type]
            locators=locs[:6],
            value=safe_val,
            url_before=url_before,
            url_after=after_path,
            element_fingerprint=fp,
            wait_after="url_change" if (url_before and url_after and _url_path(url_before) != after_path) else wait_after,
            wait_text=wait_text,
            sensitive=sensitive,
            source=self.source,
        )
        self._steps.append(step)
        return step

    def finalize(
        self,
        goals: list[Goal],
        test_case_id: int | None = None,
        version: int = 1,
    ) -> Recording:
        """Build the final Recording with extracted assertions and placeholder list."""
        assertions: list[AssertionSpec] = [
            g.assertion for g in goals if g.assertion is not None
        ]
        placeholders: list[str] = []
        seen_ph: set[str] = set()
        for step in self._steps:
            for match in _PLACEHOLDER_RE.findall(step.value):
                if match not in seen_ph:
                    seen_ph.add(match)
                    placeholders.append(match)
        return Recording(
            test_case_id=test_case_id,
            version=version,
            source=self.source,
            base_url=self.base_url,
            steps=list(self._steps),
            assertions=assertions,
            placeholders=placeholders,
        )
