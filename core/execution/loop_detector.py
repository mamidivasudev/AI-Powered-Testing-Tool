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
        self._counts: dict[str, int] = {}
        self._last_sig: str | None = None
        self._paused_total: float = 0.0
        self._last_fingerprint: str | None = None
        self._no_progress_streak: int = 0
        self._started_at: float = time.monotonic()

    def elapsed_seconds(self) -> float:
        """Active run time: wall clock minus time spent paused / waiting for a human."""
        return max(0.0, time.monotonic() - self._started_at - self._paused_total)

    def exclude_time(self, seconds: float) -> None:
        """Do not count `seconds` (pause, human intervention, approval wait) against the time budget."""
        if seconds > 0:
            self._paused_total += seconds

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
        is_assertion = tool_name in ("verify_text", "verify_element", "verify_url")
        # Immediate repetition on an unchanged state is a loop; otherwise tolerate legitimate
        # revisits of a state and only stop when the exact same step happens a 3rd time.
        count = self._counts.get(sig, 0) + 1
        consecutive = sig == self._last_sig
        self._counts[sig] = count
        self._last_sig = sig
        if consecutive or count >= 3:
            label = "assertion" if is_assertion else "action"
            return f"Repeated {label} '{tool_name}' on unchanged page state"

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
