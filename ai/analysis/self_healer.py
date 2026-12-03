"""Self-healing locator suggestions requiring human review (Section 29)."""

from __future__ import annotations

import difflib
from pydantic import BaseModel

from core.models import ObservedElement, PageObservation


class SelfHealingSuggestion(BaseModel):
    """Proposed alternative locator when an expected UI element label/locator changes."""

    original_description: str
    suggested_ref: str
    suggested_locator: str
    matched_text: str
    confidence: float
    rationale: str
    requires_human_approval: bool = True


class SelfHealer:
    """Finds candidate replacement locators without modifying objectives or expected results."""

    @staticmethod
    def _score(target: str, el: ObservedElement) -> float:
        target_l = target.lower().strip()
        candidates = [el.text, el.accessible_name, el.label, el.placeholder, el.attributes.get("id", "")]
        best = 0.0
        for c in candidates:
            if not c:
                continue
            ratio = difflib.SequenceMatcher(None, target_l, c.lower().strip()).ratio()
            best = max(best, ratio)
        # Semantic synonym boost for common auth/submit label changes (e.g. Login <-> Sign In)
        auth_synonyms = {"login", "sign in", "signin", "log in", "submit"}
        if target_l in auth_synonyms and any(c.lower().strip() in auth_synonyms for c in candidates if c):
            best = max(best, 0.88)
        return round(best, 3)

    def suggest(
        self,
        missing_target: str,
        observation: PageObservation,
        preferred_tag: str | None = None,
    ) -> SelfHealingSuggestion | None:
        best_el: ObservedElement | None = None
        best_score = 0.0
        for el in observation.elements:
            if not el.candidate_locators:
                continue
            if preferred_tag and el.tag != preferred_tag:
                continue
            sc = self._score(missing_target, el)
            if sc > best_score:
                best_score = sc
                best_el = el
        if best_el is None or best_score < 0.45:
            return None
        return SelfHealingSuggestion(
            original_description=missing_target,
            suggested_ref=best_el.ref,
            suggested_locator=best_el.candidate_locators[0],
            matched_text=best_el.text or best_el.accessible_name or best_el.placeholder,
            confidence=best_score,
            rationale=(
                f"Matched '{best_el.tag}' element '{best_el.ref}' "
                f"with accessible text '{best_el.text or best_el.accessible_name}'."
            ),
            requires_human_approval=True,
        )
