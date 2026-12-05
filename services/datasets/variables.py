"""Scoped variables and seedable synthetic test data generators (Milestone 3)."""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4


class SyntheticDataGenerator:
    """Generates non-PII synthetic test data with optional reproducible random seed."""

    def __init__(self, seed: int | None = None) -> None:
        self.seed = seed
        self._rng = random.Random(seed)

    def uuid(self) -> str:
        if self.seed is not None:
            return f"{self._rng.getrandbits(32):08x}"
        return uuid4().hex[:8]

    def email(self) -> str:
        return f"qa_{self.uuid()}@example.test"

    def name(self) -> str:
        firsts = ["Aarav", "Kavya", "Rohan", "Meera", "Vikram", "Ananya"]
        lasts = ["Synthetic", "TestUser", "Demo", "QaSample"]
        return f"{self._rng.choice(firsts)} {self._rng.choice(lasts)}"

    def phone(self) -> str:
        return "9" + "".join(str(self._rng.randint(0, 9)) for _ in range(9))

    def integer(self, low: int = 100, high: int = 9999) -> str:
        return str(self._rng.randint(low, high))

    def date_iso(self, offset_days: int = 0) -> str:
        return (datetime.now() + timedelta(days=offset_days)).strftime("%Y-%m-%d")

    def render(self, text: str) -> str:
        out = text
        if "{{TIMESTAMP}}" in out:
            out = out.replace("{{TIMESTAMP}}", datetime.now().strftime("%Y%m%d%H%M%S"))
        if "{{UNIQUE_ID}}" in out:
            out = out.replace("{{UNIQUE_ID}}", self.uuid())
        if "{{GEN_UUID}}" in out:
            out = out.replace("{{GEN_UUID}}", self.uuid())
        if "{{GEN_EMAIL}}" in out:
            out = out.replace("{{GEN_EMAIL}}", self.email())
        if "{{GEN_NAME}}" in out:
            out = out.replace("{{GEN_NAME}}", self.name())
        if "{{GEN_PHONE}}" in out:
            out = out.replace("{{GEN_PHONE}}", self.phone())
        if "{{GEN_INT}}" in out:
            out = out.replace("{{GEN_INT}}", self.integer())
        if "{{GEN_DATE}}" in out:
            out = out.replace("{{GEN_DATE}}", self.date_iso())
        return out


class VariableScopeStore:
    """Resolves variables across Project < Environment < Suite < TestCase < Runtime scopes."""

    def __init__(self) -> None:
        self.project: dict[str, str] = {}
        self.environment: dict[str, str] = {}
        self.suite: dict[str, str] = {}
        self.test_case: dict[str, str] = {}
        self.runtime: dict[str, str] = {}

    def merged(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for layer in (self.project, self.environment, self.suite, self.test_case, self.runtime):
            out.update({k: str(v) for k, v in layer.items()})
        return out

    def render(self, text: str, extra: dict[str, Any] | None = None) -> str:
        out = text
        combined = self.merged()
        if extra:
            for k, v in extra.items():
                combined[str(k)] = "" if v is None else str(v)
        for k, v in combined.items():
            out = out.replace(f"{{{{{k}}}}}", v)
        return out
