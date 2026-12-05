"""Automated Accessibility and Basic Browser Performance Adapters (Milestone 7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.browser.engine import BrowserEngine


@dataclass
class AccessibilityFinding:
    rule_id: str
    impact: str
    element: str
    description: str
    remediation: str


@dataclass
class AccessibilityReport:
    url: str
    findings: list[AccessibilityFinding] = field(default_factory=list)
    disclaimer: str = (
        "Automated accessibility checks detect common structural/ARIA issues only "
        "and cannot establish full WCAG compliance."
    )


class AccessibilityAdapter:
    """Runs deterministic DOM accessibility checks on a live Playwright page."""

    def audit(self, browser: BrowserEngine) -> AccessibilityReport:
        raw: list[dict[str, str]] = browser.page.evaluate(
            """() => {
              const out = [];
              if (!document.documentElement.getAttribute('lang')) {
                out.push({rule_id:'html-has-lang', impact:'moderate', element:'<html>', description:'Missing lang attribute on <html>', remediation:'Add lang="en" to <html>'});
              }
              if (!document.title || !document.title.trim()) {
                out.push({rule_id:'document-title', impact:'serious', element:'<head>', description:'Missing document <title>', remediation:'Provide a descriptive <title>'});
              }
              document.querySelectorAll('img').forEach((img, idx) => {
                if (!img.hasAttribute('alt')) {
                  out.push({rule_id:'image-alt', impact:'critical', element:`img[${idx}]`, description:'Image missing alt attribute', remediation:'Add alt text or alt="" for decorative images'});
                }
              });
              document.querySelectorAll('input:not([type="hidden"]), select, textarea').forEach((el, idx) => {
                const id = el.id;
                const hasLbl = id && document.querySelector(`label[for="${CSS.escape(id)}"]`);
                const hasAria = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby');
                if (!hasLbl && !hasAria && !el.closest('label')) {
                  out.push({rule_id:'label', impact:'critical', element: el.tagName.toLowerCase() + `[${idx}]`, description:'Form control missing accessible label', remediation:'Associate a <label for=...> or aria-label'});
                }
              });
              document.querySelectorAll('button, a').forEach((el, idx) => {
                const txt = (el.innerText || '').trim();
                const aria = el.getAttribute('aria-label') || '';
                if (!txt && !aria) {
                  out.push({rule_id:'empty-interactive', impact:'serious', element: el.tagName.toLowerCase() + `[${idx}]`, description:'Interactive control has no accessible name', remediation:'Add visible text or aria-label'});
                }
              });
              return out;
            }"""
        )
        return AccessibilityReport(
            url=browser.page.url,
            findings=[AccessibilityFinding(**item) for item in raw],
        )


@dataclass
class PerformanceSnapshot:
    url: str
    dom_content_loaded_ms: float
    load_event_ms: float
    failed_request_count: int
    within_threshold: bool
    note: str = "Basic browser timing observation (not dedicated load/stress testing)."


class PerformanceAdapter:
    """Collects basic navigation timing and failed-request metrics from Playwright."""

    def measure(self, browser: BrowserEngine, max_load_ms: float = 5000.0) -> PerformanceSnapshot:
        timing: dict[str, Any] = browser.page.evaluate(
            """() => {
              const nav = performance.getEntriesByType('navigation')[0];
              if (nav) {
                return { dcl: nav.domContentLoadedEventEnd, load: nav.loadEventEnd };
              }
              const t = performance.timing;
              return { dcl: Math.max(0, t.domContentLoadedEventEnd - t.navigationStart), load: Math.max(0, t.loadEventEnd - t.navigationStart) };
            }"""
        )
        dcl = round(float(timing.get("dcl") or 0.0), 2)
        load_ms = round(float(timing.get("load") or 0.0), 2)
        return PerformanceSnapshot(
            url=browser.page.url,
            dom_content_loaded_ms=dcl,
            load_event_ms=load_ms,
            failed_request_count=len(browser.failed_requests),
            within_threshold=(load_ms <= max_load_ms and len(browser.failed_requests) == 0),
        )
