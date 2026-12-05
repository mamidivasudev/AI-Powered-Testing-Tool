"""Controlled AI Application Discovery under SafetyPolicyEngine (Milestone 6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config.settings import AppSettings
from core.browser.engine import BrowserEngine
from core.observation.dom_observer import DOMObserver
from core.safety.policy import SafetyPolicyEngine


@dataclass
class DiscoveredPage:
    url: str
    title: str
    inputs: list[str] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)


@dataclass
class ApplicationMap:
    base_url: str
    pages: list[DiscoveredPage] = field(default_factory=list)
    suggested_scenarios: list[dict[str, str]] = field(default_factory=list)


class AppDiscovery:
    """Read-only, host-restricted page & control discovery."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()
        self.observer = DOMObserver()

    def discover(self, start_url: str, max_pages: int = 5) -> ApplicationMap:
        cfg = self.settings.execution.model_copy()
        cfg.read_only = True
        safety = SafetyPolicyEngine(cfg)
        safety.pin_target(start_url)
        dec = safety.validate_url(start_url)
        if not dec.allowed:
            raise ValueError(f"BLOCKED: {dec.reason}")

        app_map = ApplicationMap(base_url=start_url)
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
                browser.navigate(cur)
                obs = self.observer.observe(browser.active_target, browser.console_errors, browser.failed_requests)

                inputs = [
                    el.label or el.placeholder or el.accessible_name or el.attributes.get("name", "")
                    for el in obs.elements
                    if el.tag in ("input", "textarea", "select")
                ]
                buttons = [
                    el.accessible_name or el.text
                    for el in obs.elements
                    if el.tag == "button" or el.role == "button"
                ]
                links = []
                for el in obs.elements:
                    href = el.attributes.get("href", "")
                    if href and not href.startswith("#") and not href.lower().startswith("javascript:"):
                        full = browser.page.evaluate("(h) => new URL(h, window.location.href).href", href)
                        links.append(full)
                        if full not in visited and safety.validate_url(full).allowed:
                            queue.append(full)

                app_map.pages.append(
                    DiscoveredPage(
                        url=browser.page.url,
                        title=obs.title,
                        inputs=[i for i in inputs if i],
                        buttons=[b for b in buttons if b],
                        links=list(dict.fromkeys(links)),
                    )
                )
                if inputs and buttons:
                    app_map.suggested_scenarios.append(
                        {
                            "title": f"Form workflow on {obs.title or browser.page.url}",
                            "url": browser.page.url,
                            "observed_controls": f"Inputs: {', '.join(i for i in inputs if i)}; Buttons: {', '.join(b for b in buttons if b)}",
                            "note": "Observed UI workflow (human review required to define expected business outcome).",
                        }
                    )
            return app_map
        finally:
            browser.close()
