"""Manual browser recorder using Playwright init script + expose_binding (Section 5b)."""

from __future__ import annotations

import threading
from typing import Any, Callable

from config.settings import AppSettings
from core.browser.engine import BrowserEngine
from core.models import (
    AssertionSpec,
    Goal,
    ObservedElement,
    Recording,
)
from core.observation.dom_observer import _build_candidate_locators
from core.planner.planner import _spec_from_expected
from core.recording.builder import RecordingBuilder
from core.safety.policy import SafetyPolicyEngine


_RECORDER_INIT_SCRIPT = """
(() => {
  if (window.__recordOnceInstalled) return;
  window.__recordOnceInstalled = true;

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

  function extractElementInfo(rawEl) {
    let el = rawEl;
    if (!el || !el.tagName) return null;
    if (el.closest('[data-recordonce-overlay="true"]')) return null;
    let tag = el.tagName.toLowerCase();
    if (!['a','button','input','select','textarea','label'].includes(tag)) {
      const clickable = el.closest('a,button,label,[role="button"],[role="link"],[role="switch"],[role="option"],[role="tab"],[role="menuitem"],[role="radio"],[role="checkbox"]');
      if (clickable) { el = clickable; tag = el.tagName.toLowerCase(); }
    }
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
    return {
      tag,
      role,
      accessible_name: (ariaLabel || label || text || placeholder).slice(0, 120),
      label: label.slice(0, 80),
      placeholder: placeholder.slice(0, 80),
      input_type: inputType,
      text,
      attributes: attrs,
      css_path: cssPath(el)
    };
  }

  function emit(action, el, value) {
    if (typeof window.__recordOnceEvent !== 'function') return;
    const info = el ? extractElementInfo(el) : null;
    if (el && !info) return;
    window.__recordOnceEvent({
      action,
      element: info,
      value: String(value || ''),
      url: window.location.href
    });
  }

  let lastCbAt = 0;
  let lastCbEl = null;

  function isElVisible(el) {
    const cs = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return (
      cs.display !== 'none' &&
      cs.visibility !== 'hidden' &&
      parseFloat(cs.opacity || '1') > 0 &&
      rect.width > 1 &&
      rect.height > 1
    );
  }

  document.addEventListener('click', (ev) => {
    const el = ev.target;
    if (!el) return;
    const tag = el.tagName ? el.tagName.toLowerCase() : '';
    const t = (el.getAttribute && (el.getAttribute('type') || '')).toLowerCase();
    if (tag === 'input' && (t === 'checkbox' || t === 'radio')) {
      if (isElVisible(el)) {
        lastCbAt = Date.now();
        lastCbEl = el;
        emit('click', el, '');
      } else if (!el.closest('label')) {
        const host = el.closest('p-checkbox,p-tableheadercheckbox,p-tablerowcheckbox,[role="checkbox"],[role="radio"]') || el.parentElement;
        if (host) {
          const hRect = host.getBoundingClientRect();
          if (hRect.width > 1 && hRect.height > 1) {
            lastCbAt = Date.now();
            lastCbEl = el;
            emit('click', host, '');
          }
        }
      }
      return;
    }
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    emit('click', el, '');
  }, true);

  document.addEventListener('input', (ev) => {
    const el = ev.target;
    if (!el || !el.tagName) return;
    const tag = el.tagName.toLowerCase();
    const t = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && (t === 'checkbox' || t === 'radio')) return;
    if (tag === 'select') return;
    // A show-password toggle flips type to "text": still treat it as a password by name/id/label hints.
    const hint = [el.getAttribute('name'), el.id, el.getAttribute('autocomplete')].join(' ');
    const isPw = t === 'password' || /(password|passwd|passcode|pwd)/i.test(hint);
    const val = isPw ? '{{TEST_PASSWORD}}' : (el.value || '');
    emit('fill', el, val);
  }, true);

  document.addEventListener('change', (ev) => {
    const el = ev.target;
    if (!el || !el.tagName) return;
    const tag = el.tagName.toLowerCase();
    const t = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'select') {
      emit('select_option', el, el.value || '');
    } else if (tag === 'input' && (t === 'checkbox' || t === 'radio')) {
      if (lastCbEl === el && Date.now() - lastCbAt < 400) {
        return;
      }
      if (isElVisible(el)) {
        emit(el.checked ? 'check' : 'uncheck', el, '');
      } else if (!el.closest('label')) {
        const host = el.closest('p-checkbox,p-tableheadercheckbox,p-tablerowcheckbox,[role="checkbox"],[role="radio"]') || el.parentElement;
        if (host) {
          const hRect = host.getBoundingClientRect();
          if (hRect.width > 1 && hRect.height > 1) {
            emit('click', host, '');
          }
        }
      }
    }
  }, true);

  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === 'Tab' || ev.key === 'Escape') {
      emit('press_key', null, ev.key);
    }
  }, true);

  let lastScrollY = window.scrollY || 0;
  const containerScrollTop = new WeakMap();
  let scrollTimer = null;
  document.addEventListener('scroll', (ev) => {
    const target = ev.target;
    if (scrollTimer) clearTimeout(scrollTimer);
    scrollTimer = setTimeout(() => {
      if (!target || target === document || target === document.documentElement || target === document.body) {
        const curY = window.scrollY || 0;
        const delta = Math.round(curY - lastScrollY);
        if (Math.abs(delta) >= 80) {
          emit('scroll', null, (delta > 0 ? 'down:' : 'up:') + Math.abs(delta));
          lastScrollY = curY;
        }
      } else if (target.nodeType === 1 && target.scrollHeight > target.clientHeight + 20) {
        const prevTop = containerScrollTop.get(target) || 0;
        const curTop = target.scrollTop || 0;
        const delta = Math.round(curTop - prevTop);
        if (Math.abs(delta) >= 80) {
          emit('scroll', target, (delta > 0 ? 'down:' : 'up:') + Math.abs(delta));
          containerScrollTop.set(target, curTop);
        }
      }
    }, 300);
  }, true);
})();
"""


class ManualRecorder:
    """Records manual browser interactions into a secret-free Recording."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        on_step: Callable[[int], None] | None = None,
        secrets: dict[str, str] | None = None,
    ) -> None:
        self.settings = settings or AppSettings()
        self.on_step = on_step
        self._secrets = dict(secrets or {})
        # record_step runs on the Playwright thread, undo on the UI thread.
        self._lock = threading.Lock()
        self.safety = SafetyPolicyEngine(self.settings.execution)
        self.browser: BrowserEngine | None = None
        self.builder: RecordingBuilder | None = None
        self.paused = False
        self.blocked_navigations: list[str] = []
        self._last_url = ""
        self._active_tab = 0

    @property
    def step_count(self) -> int:
        return len(self.builder._steps) if self.builder is not None else 0

    def start(self, url: str) -> None:
        self.safety.pin_target(url)
        decision = self.safety.validate_url(url)
        if not decision.allowed:
            raise ValueError(f"BLOCKED: {decision.reason}")

        self.builder = RecordingBuilder(base_url=url, source="manual", secrets=self._secrets)
        self.browser = BrowserEngine(
            config=self.settings.execution,
            request_validator=lambda req_url, method, is_nav: self._validate_req(req_url, method, is_nav),
        )
        try:
            self.browser.start()
            assert self.browser._context is not None
            self.browser._context.add_init_script(_RECORDER_INIT_SCRIPT)
            # Context-level so popups / target=_blank tabs are recorded too (their events carry the source page).
            self.browser._context.expose_binding("__recordOnceEvent", self._on_js_event)
            self.browser.navigate(url)
            self._last_url = self.browser.page.url
        except Exception:
            self.browser.close()
            self.browser = None
            raise

    def _validate_req(self, req_url: str, method: str, is_nav: bool) -> bool:
        dec = self.safety.validate_network_request(req_url, method, is_nav)
        if not dec.allowed and is_nav:
            self.blocked_navigations.append(req_url)
        return dec.allowed

    def _tab_index_of(self, source: Any) -> int | None:
        """Index (in context.pages) of the tab that raised a binding call, if it can be determined."""
        try:
            page = source["page"] if isinstance(source, dict) else getattr(source, "page", None)
            ctx = self.browser._context if self.browser is not None else None
            if page is None or ctx is None:
                return None
            return ctx.pages.index(page)
        except Exception:  # noqa: BLE001
            return None

    def _on_js_event(self, source: Any, payload: dict[str, Any]) -> None:
        if self.paused or self.builder is None:
            return
        action = str(payload.get("action", ""))
        raw_el = payload.get("element")
        val = str(payload.get("value", ""))
        cur_url = str(payload.get("url", self._last_url))

        obs_el: ObservedElement | None = None
        if isinstance(raw_el, dict):
            obs_el = ObservedElement(
                ref="m1",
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
            if obs_el.input_type == "password":
                val = "{{TEST_PASSWORD}}"

        with self._lock:
            tab_idx = self._tab_index_of(source)
            if tab_idx is not None and tab_idx != self._active_tab:
                # The user moved to another tab/popup (or back after it closed): replay must follow.
                self.builder.record_step("switch_tab", None, str(tab_idx), url_before=self._last_url, url_after=cur_url)
                self._active_tab = tab_idx
                if self.on_step:
                    self.on_step(self.step_count)
            self.builder.record_step(
                action=action,
                element=obs_el,
                value=val,
                url_before=self._last_url,
                url_after=cur_url,
            )
        self._last_url = cur_url
        if self.on_step:
            self.on_step(self.step_count)

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def undo_last_step(self) -> bool:
        """Remove the most recently recorded step, if any."""
        with self._lock:
            popped = bool(self.builder is not None and self.builder._steps)
            if popped:
                self.builder._steps.pop()  # type: ignore[union-attr]
        if popped and self.on_step:
            self.on_step(self.step_count)
        return popped

    def poll(self, timeout_ms: int = 100) -> None:
        """Pump Playwright events while waiting for user interaction."""
        ctx = self.browser._context if self.browser is not None else None
        if ctx is not None and ctx.pages:
            # Pump events on whichever tab still exists (the first tab may have been closed by the user).
            ctx.pages[0].wait_for_timeout(timeout_ms)

    def stop(
        self,
        expected_results: list[str] | None = None,
        test_case_id: int | None = None,
    ) -> Recording:
        try:
            goals = [
                Goal(
                    goal_id=f"G{i}",
                    description=f"Verify {exp}",
                    expected_result=exp,
                    assertion=_spec_from_expected(f"A{i}", exp),
                )
                for i, exp in enumerate(expected_results or [], start=1)
                if exp.strip()
            ]
            assert self.builder is not None
            return self.builder.finalize(goals=goals, test_case_id=test_case_id)
        finally:
            if self.browser is not None:
                try:
                    self.browser.close()
                except Exception:  # noqa: BLE001
                    pass
                self.browser = None
