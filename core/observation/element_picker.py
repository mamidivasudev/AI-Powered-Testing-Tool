"""Visual Element Inspector (Pick Element) for Playwright Chromium (Milestone 2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config.settings import AppSettings
from core.browser.engine import BrowserEngine
from core.models import ObservedElement, RecordedLocator
from core.observation.dom_observer import _build_candidate_locators
from core.recording.builder import build_fingerprint, build_locators_from_element
from core.safety.policy import SafetyPolicyEngine

_PICKER_SCRIPT = """
(() => {
  if (window.__recordOncePickerActive) return;
  window.__recordOncePickerActive = true;

  const box = document.createElement('div');
  box.setAttribute('data-recordonce-overlay', 'true');
  box.style.cssText = [
    'position:fixed', 'pointer-events:none', 'z-index:2147483647',
    'border:2px solid #8b5cf6', 'background:rgba(139,92,246,0.14)',
    'border-radius:4px', 'display:none', 'transition:all 0.05s ease'
  ].join(';');
  document.documentElement.appendChild(box);

  function cssPath(el) {
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'html') {
      if (cur.id && /^[a-zA-Z_][\\w-]*$/.test(cur.id)) {
        parts.unshift('#' + cur.id);
        break;
      }
      let idx = 1;
      let sib = cur.previousElementSibling;
      while (sib) {
        if (sib.tagName === cur.tagName) idx++;
        sib = sib.previousElementSibling;
      }
      parts.unshift(cur.tagName.toLowerCase() + ':nth-of-type(' + idx + ')');
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  }

  function xpathOf(el) {
    if (el.id) return `//*[@id="${el.id}"]`;
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      let idx = 1;
      let sib = cur.previousElementSibling;
      while (sib) {
        if (sib.tagName === cur.tagName) idx++;
        sib = sib.previousElementSibling;
      }
      parts.unshift(cur.tagName.toLowerCase() + `[${idx}]`);
      cur = cur.parentElement;
    }
    return '/' + parts.join('/');
  }

  function onMove(ev) {
    const el = ev.target;
    if (!el || el === box || (el.closest && el.closest('[data-recordonce-overlay="true"]'))) return;
    const r = el.getBoundingClientRect();
    box.style.display = 'block';
    box.style.left = r.left + 'px';
    box.style.top = r.top + 'px';
    box.style.width = r.width + 'px';
    box.style.height = r.height + 'px';
  }

  function onClick(ev) {
    const el = ev.target;
    if (!el || el === box) return;
    ev.preventDefault();
    ev.stopPropagation();
    cleanup();
    const tag = el.tagName.toLowerCase();
    const inputType = (el.getAttribute('type') || '').toLowerCase();
    let label = '';
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = lbl.innerText.trim();
    }
    if (!label && el.closest('label')) label = el.closest('label').innerText.trim();
    const ariaLabel = el.getAttribute('aria-label') || '';
    const text = (el.innerText || '').trim().slice(0, 120);
    const placeholder = el.getAttribute('placeholder') || '';
    const role = el.getAttribute('role') || (tag === 'button' ? 'button' : (tag === 'a' ? 'link' : ''));
    const attrs = {};
    for (const k of ['id', 'name', 'data-testid', 'data-action', 'href', 'type', 'class']) {
      const v = el.getAttribute(k);
      if (v) attrs[k] = v.slice(0, 120);
    }
    if (typeof window.__recordOncePicked === 'function') {
      window.__recordOncePicked({
        tag, role,
        accessible_name: (ariaLabel || label || text || placeholder).slice(0, 120),
        label: label.slice(0, 80),
        placeholder: placeholder.slice(0, 80),
        input_type: inputType,
        text,
        attributes: attrs,
        css_path: cssPath(el),
        xpath: xpathOf(el),
        frame_url: window.location.href
      });
    }
  }

  function cleanup() {
    window.__recordOncePickerActive = false;
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    if (box.parentNode) box.parentNode.removeChild(box);
  }

  document.addEventListener('mousemove', onMove, true);
  document.addEventListener('click', onClick, true);
})();
"""


@dataclass
class PickedElement:
    """Ranked locators and fingerprint captured by Visual Element Inspector."""

    locators: list[RecordedLocator] = field(default_factory=list)
    fingerprint: dict[str, Any] = field(default_factory=dict)
    frame_url: str = ""
    xpath_fallback: str = ""


def build_picked_element(raw_el: dict[str, Any]) -> PickedElement:
    """Convert raw JS inspector payload into ranked RecordedLocators + fingerprint."""
    obs_el = ObservedElement(
        ref="pick1",
        tag=raw_el.get("tag", ""),
        role=raw_el.get("role", ""),
        accessible_name=raw_el.get("accessible_name", ""),
        label=raw_el.get("label", ""),
        placeholder=raw_el.get("placeholder", ""),
        input_type=raw_el.get("input_type", ""),
        text=raw_el.get("text", ""),
        attributes=raw_el.get("attributes", {}),
        candidate_locators=_build_candidate_locators(raw_el),
    )
    locs = build_locators_from_element(obs_el)
    xpath = str(raw_el.get("xpath", ""))
    if xpath and all(l.value != f"xpath={xpath}" for l in locs):
        locs.append(RecordedLocator(strategy="css", value=f"xpath={xpath}"))
    return PickedElement(
        locators=locs,
        fingerprint=build_fingerprint(obs_el),
        frame_url=str(raw_el.get("frame_url", "")),
        xpath_fallback=xpath,
    )


class ElementPicker:
    """Launches a controlled Chromium window, highlights hovered elements, and captures 1 click."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()

    def pick(self, url: str, timeout_sec: float = 60.0) -> PickedElement | None:
        cfg = self.settings.execution.model_copy()
        cfg.headless = False
        safety = SafetyPolicyEngine(cfg)
        safety.pin_target(url)
        dec = safety.validate_url(url)
        if not dec.allowed:
            raise ValueError(f"BLOCKED: {dec.reason}")

        captured: list[PickedElement] = []
        browser = BrowserEngine(
            config=cfg,
            request_validator=lambda req_url, method, is_nav: safety.validate_network_request(
                req_url, method, is_nav
            ).allowed,
        )
        try:
            browser.start()
            browser.page.expose_binding(
                "__recordOncePicked",
                lambda _src, payload: captured.append(build_picked_element(payload)),
            )
            browser.navigate(url)
            browser.page.evaluate(_PICKER_SCRIPT)
            waited = 0.0
            while not captured and waited < timeout_sec:
                browser.page.wait_for_timeout(120)
                waited += 0.12
            return captured[0] if captured else None
        finally:
            browser.close()
