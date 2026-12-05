"""Safe AI Exploratory Testing mode (Milestone 6)."""

from __future__ import annotations

from dataclasses import dataclass, field

from config.settings import AppSettings, SCREENSHOTS_DIR
from core.browser.engine import BrowserEngine
from core.observation.dom_observer import DOMObserver
from core.safety.policy import SafetyPolicyEngine


@dataclass
class ExploratoryFinding:
    """Potential defect discovered during exploratory testing (unverified until confirmed)."""

    description: str
    url: str
    reproduction_steps: list[str] = field(default_factory=list)
    screenshot: str = ""
    logs: list[str] = field(default_factory=list)
    suggested_severity: str = "Minor"
    verification_status: str = "Potential Defect (Unverified)"


class ExploratoryRunner:
    """Explores authorized pages within safety bounds to surface errors and broken flows."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()
        self.observer = DOMObserver()

    def explore(self, start_url: str, objective: str = "Explore application", max_pages: int = 5) -> list[ExploratoryFinding]:
        cfg = self.settings.execution.model_copy()
        cfg.read_only = True
        safety = SafetyPolicyEngine(cfg)
        safety.pin_target(start_url)
        if not safety.validate_url(start_url).allowed:
            raise ValueError(f"BLOCKED: {start_url}")

        findings: list[ExploratoryFinding] = []
        visited: set[str] = set()
        queue: list[str] = [start_url]
        browser = BrowserEngine(
            config=cfg,
            request_validator=lambda req_url, method, is_nav: safety.validate_network_request(
                req_url, method, is_nav
            ).allowed,
        )
        try:
            browser.start()
            while queue and len(visited) < max_pages:
                cur = queue.pop(0)
                if cur in visited or not safety.validate_url(cur).allowed:
                    continue
                visited.add(cur)
                before_err_count = len(browser.console_errors)
                before_req_count = len(browser.failed_requests)
                browser.navigate(cur)
                obs = self.observer.observe(browser.active_target, browser.console_errors, browser.failed_requests)

                new_console = browser.console_errors[before_err_count:]
                new_reqs = browser.failed_requests[before_req_count:]
                if new_console or new_reqs:
                    shot = browser.screenshot(SCREENSHOTS_DIR / f"explore_{len(findings) + 1}.png")
                    findings.append(
                        ExploratoryFinding(
                            description=f"Runtime console/network errors on {browser.page.url} ({objective})",
                            url=browser.page.url,
                            reproduction_steps=[f"Navigate to {browser.page.url}"],
                            screenshot=shot,
                            logs=new_console + new_reqs,
                            suggested_severity="Major" if new_reqs else "Minor",
                        )
                    )
                for el in obs.elements:
                    href = el.attributes.get("href", "")
                    if href and not href.startswith("#") and not href.lower().startswith("javascript:"):
                        full = browser.page.evaluate("(h) => new URL(h, window.location.href).href", href)
                        if full not in visited and safety.validate_url(full).allowed:
                            queue.append(full)
            return findings
        finally:
            browser.close()
