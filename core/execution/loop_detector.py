"""Loop detection and execution bounds enforcement (Section 19)."""

from __future__ import annotations

import json
import time
from typing import Any

from config.settings import ExecutionConfig


class LoopDetector:
    """Prevents endless AI action loops and no-progress repetition."""

    def __init__(self, config: ExecutionConfig | None = None) -> None:
        self.config = config or ExecutionConfig()
        self._seen_signatures: set[str] = set()
        self._seen_assertions: set[str] = set()
        self._last_fingerprint: str | None = None
        self._no_progress_streak: int = 0
        self._started_at: float = time.monotonic()

    def elapsed_seconds(self) -> float:
        return time.monotonic() - self._started_at

    def check_limits(self, action_count: int) -> str | None:
        """Return a termination reason if max actions or max duration is exceeded."""
        if action_count >= self.config.max_actions:
            return f"Maximum action limit reached ({self.config.max_actions})"
        if self.elapsed_seconds() >= self.config.max_duration_sec:
            return f"Maximum execution duration reached ({self.config.max_duration_sec}s)"
        return None

    def check_and_record_action(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        page_fingerprint: str,
    ) -> str | None:
        """Detect repeated identical actions on an unchanged page state."""
        sig = json.dumps(
            {"tool": tool_name, "args": arguments, "fp": page_fingerprint},
            sort_keys=True,
        )
        if tool_name in ("verify_text", "verify_element", "verify_url"):
            if sig in self._seen_assertions:
                return f"Repeated assertion '{tool_name}' on unchanged page state"
            self._seen_assertions.add(sig)
        else:
            if sig in self._seen_signatures:
                return f"Repeated action '{tool_name}' on unchanged page state"
            self._seen_signatures.add(sig)

        if self._last_fingerprint == page_fingerprint and tool_name not in (
            "inspect_page",
            "take_screenshot",
            "read_text",
            "verify_text",
            "verify_element",
            "verify_url",
        ):
            self._no_progress_streak += 1
        else:
            self._no_progress_streak = 0
        self._last_fingerprint = page_fingerprint

        if self._no_progress_streak >= 4:
            return "No page state progress across 4 consecutive actions"
        return None
