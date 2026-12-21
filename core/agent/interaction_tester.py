"""Safe in-page interaction testing for Auto Explore Menus: buttons that open things, search boxes, filters.

Two independent layers keep this non-destructive:

1. **Allow-list of controls** - only openers/viewers (Add, New, Edit, View, Filter, date pickers...), search boxes,
   filter dropdowns outside tables and filter checkboxes (next to a dropdown or a Search button; ticked, searched and
   unticked) are used. Save/Delete/Export/Approve/... buttons, per-row dropdowns and checkboxes, switches and other
   checkboxes are never touched, and inside an opened pop-up only Close/Cancel/Escape is used.
2. **Write guard** - while interacting, requests that would change data are aborted in the browser, whatever the
   button is called. If anything was ever blocked, the guard stays on for the rest of the run so that an SDK retry
   cannot deliver the write later.

Limit: data sent over WebSockets cannot be intercepted by the guard (layer 1 still applies).
"""

from __future__ import annotations

import re
import threading
from typing import Any, Callable
from urllib.parse import urlsplit

from core.agent.form_tester import _CSS_PATH_JS, FormCheck
from core.browser.engine import BrowserEngine
from core.models import ObservedElement, PageObservation, ToolCallRequest
from core.safety.policy import SafetyPolicyEngine

# POSTs that only read (search/list APIs, Firestore Listen/runQuery, token refresh).
_READ_POST_RE = re.compile(
    r"(search|query|/list\b|filter|fetch|lookup|/listen/|:runquery|:runaggregationquery|:batchget|token|signin|login)",
    re.IGNORECASE,
)
_WRITE_PATH_RE = re.compile(r"(/write/channel|:commit|:batchwrite|create|update|delete|save|remove|insert)", re.IGNORECASE)

_SAFE_LABEL_RE = re.compile(
    r"^\W*(add|new|create|edit|view|details?|show|filters?|columns?|sort|more|preview|manage|expand|collapse|info|help|"
    r"all time|today|this (week|month|year)|date|options|search)\b",
    re.IGNORECASE,
)
_UNSAFE_LABEL_RE = re.compile(
    r"\b(save|submit|delete|remove|approve|reject|confirm|pay|refund|send|publish|import|export|download|upload|"
    r"log ?out|sign ?out|reset|clear|block|ban|activate|deactivate|disable|enable|archive|ship|dispatch|deliver|print|"
    r"assign|invite|reply|sync|generate|apply|update|mark|cart|buy|duplicate|clone|restore|accept|decline|cancel order|show all|hide|select all|toggle)",
    re.IGNORECASE,
)

_COLLECT_CONTROLS_JS = (
    "() => {"
    + _CSS_PATH_JS
    + """
  const shown = (el) => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 1 && r.height > 1;
  };
  // Menus/tabs belong to the crawler; anything already in a dialog is only ever closed.
  const outside = 'nav, aside, header, [role=navigation], [role=tablist], [role=menu], [role=dialog], [aria-modal=true], .modal';
  const out = [];
  document.querySelectorAll('input, select, button, [role=button], a:not([href]), a[href="#"]').forEach((el) => {
    if (!shown(el) || el.disabled || el.closest(outside)) return;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const hint = [el.getAttribute('placeholder'), el.getAttribute('aria-label'), el.getAttribute('name'), el.id].join(' ');
    const inRow = !!el.closest('tbody tr, [role=row]');
    const addDropdown = (text) => {
      const name = text.trim().replace(/\\s+/g, ' ').slice(0, 40);
      const same = out.filter((c) => c.kind === 'listbox' && c.field === name).length;
      out.push({kind: 'listbox', selector: cssPath(el), field: name, label: same ? name + ' (' + (same + 1) + ')' : name});
    };
    // Filter checkboxes only: beside a dropdown or a Search button, not in a row, not an on/off switch.
    if (tag === 'input' && type === 'checkbox') {
      if (inRow || el.getAttribute('role') === 'switch') return;
      for (let box = el, n = 0; box && n < 3; box = box.parentElement, n++)
        if (/MuiSwitch|(^|[\\s_-])(switch|toggle)([\\s_-]|$)/i.test(box.getAttribute('class') || '')) return;
      let filterBar = false;
      for (let box = el.parentElement, n = 0; box && box !== document.body && n < 5 && !filterBar; box = box.parentElement, n++)
        filterBar = !!box.querySelector('select, [aria-haspopup=listbox], [role=combobox]')
          || [...box.querySelectorAll('button')].some((b) => /^\\s*(search|filter)\\s*$/i.test(b.innerText));
      if (!filterBar) return;
      const name = (el.labels?.[0]?.innerText || el.closest('label')?.innerText || el.getAttribute('aria-label')
        || el.parentElement?.parentElement?.innerText || 'checkbox').trim().replace(/\\s+/g, ' ').slice(0, 40);
      out.push({kind: 'checkbox', selector: cssPath(el), label: name});
      return;
    }
    // Type-to-search dropdowns (autocomplete / combo box): a text input that offers a list.
    if (tag === 'input' && !['hidden', 'checkbox', 'radio'].includes(type) && !el.readOnly
        && (el.getAttribute('aria-autocomplete') || el.getAttribute('role') === 'combobox' || el.closest('[role=combobox]'))) {
      if (inRow) return;
      let field = '';
      for (let box = el.parentElement, n = 0; box && n < 3 && !field; box = box.parentElement, n++)
        field = box.querySelector('label')?.innerText || '';
      addDropdown(field || el.getAttribute('aria-label') || el.getAttribute('placeholder') || 'dropdown ' + (out.length + 1));
      return;
    }
    if (tag === 'input') {
      const isSearch = type === 'search' || (['', 'text'].includes(type) && /search|filter/i.test(hint));
      if (isSearch && !inRow) out.push({kind: 'search', selector: cssPath(el),
        label: (el.getAttribute('placeholder') || el.getAttribute('aria-label') || 'search').slice(0, 50)});
      return;
    }
    if (tag === 'select') {
      if (inRow) return;  // a per-record dropdown (e.g. order status) usually saves on change
      const first = el.options.length ? el.options[0].text : '';
      out.push({kind: 'select', selector: cssPath(el), value: el.value,
        label: (el.getAttribute('aria-label') || el.getAttribute('name') || first || 'dropdown').trim().slice(0, 50),
        options: Array.from(el.options).filter(o => !o.disabled && o.value !== el.value).map(o => o.value)});
      return;
    }
    if (type === 'submit' && el.closest('form')) return;
    // On/off switches usually save the moment they are flipped.
    if (el.getAttribute('role') === 'switch' || el.hasAttribute('aria-pressed') || el.hasAttribute('aria-checked')) return;
    // Custom dropdowns (e.g. Material UI) are named by their field label, not by the chosen value.
    if (el.getAttribute('aria-haspopup') === 'listbox') {
      if (inRow) return;
      const ids = (el.getAttribute('aria-labelledby') || '').split(' ').filter((i) => i && i !== el.id);
      const field = ids.map((i) => document.getElementById(i)?.innerText || '').join(' ').trim()
        || (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]')?.innerText)
        || el.parentElement?.parentElement?.querySelector('label')?.innerText
        || el.getAttribute('aria-label') || el.innerText.replace(/\\u200b/g, '').trim() || 'dropdown ' + (out.length + 1);
      addDropdown(field);
      return;
    }
    const label = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim().replace(/\\s+/g, ' ');
    if (!label || label.length > 40) return;
    out.push({kind: 'button', selector: cssPath(el), label, id: el.id || '',
      popup: !!el.getAttribute('aria-haspopup') || /[\\u25bc\\u25be]$/.test(label),
      data_action: el.getAttribute('data-action') || ''});
  });
  return out;
}"""
)

# Number of open pop-ups: semantic dialogs plus large fixed overlays (Tailwind-style modals/drawers).
_OVERLAY_JS = """
() => {
  const shown = (el) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0' && r.width > 1 && r.height > 1; };
  const sem = Array.from(document.querySelectorAll('[role=dialog], [aria-modal=true], .modal, dialog[open]')).filter(shown).length;
  const area = innerWidth * innerHeight;
  const fixed = Array.from(document.querySelectorAll('body *')).filter((el) => {
    const cs = getComputedStyle(el);
    if (cs.position !== 'fixed' || !(parseInt(cs.zIndex, 10) > 0) || !shown(el)) return false;
    const r = el.getBoundingClientRect(); return r.width * r.height > area * 0.2;
  }).length;
  return sem + fixed;
}
"""

_CLOSE_SELECTOR = (
    '[aria-label*="close" i]:visible, button:has-text("Close"):visible, button:has-text("Cancel"):visible, '
    'button:has-text("×"):visible, button:has-text("✕"):visible'
)

_TEXT_JS = "() => (document.body ? document.body.innerText : '').trim()"


class WriteGuard:
    """Aborts data-changing requests while ``active`` (latched on forever once something was blocked)."""

    def __init__(self) -> None:
        self.active = False
        self.latched = False
        self.blocked: list[str] = []

    def allows(self, url: str, method: str) -> bool:
        if not (self.active or self.latched) or method.upper() in ("GET", "HEAD", "OPTIONS"):
            return True
        path = urlsplit(url).path
        if method.upper() == "POST" and _READ_POST_RE.search(path) and not _WRITE_PATH_RE.search(path):
            return True
        self.latched = True
        self.blocked.append(f"{method.upper()} {url}")
        return False

    def was_blocked(self, request_line: str) -> bool:
        return request_line in self.blocked


def row_label(label: str) -> str:
    """'More for Anna' / 'More for Ben' are one control repeated per row: try it once."""
    return re.sub(r"\s+for\s+.+$", "", label, flags=re.IGNORECASE)


def _seen_key(ctl: dict[str, Any], screen: str = "") -> tuple[str, str]:
    """Same control on another screen; per-row buttons match by their shared label alone.

    Filters and Search belong to their screen (each report has its own data), so they are tried on every one.
    """
    base = row_label(ctl["label"])
    if ctl["kind"] != "button" or base.strip().lower() == "search":
        return (base, f"{screen}|{ctl['selector']}")
    return (base, "" if base != ctl["label"] else ctl["selector"])


def is_safe_button(label: str, popup: bool = False) -> bool:
    """Allow-list decision for an in-page button."""
    if _UNSAFE_LABEL_RE.search(label):
        return False
    return popup or bool(_SAFE_LABEL_RE.search(label))


class InteractionTester:
    """Exercises safe in-page controls on whatever screen the browser is showing."""

    def __init__(
        self,
        safety: SafetyPolicyEngine,
        guard: WriteGuard,
        error_re: re.Pattern[str],
        max_actions: int = 25,
        action_timeout_ms: int = 5000,
    ) -> None:
        self.safety = safety
        self.guard = guard
        self.error_re = error_re
        self.max_actions = max_actions
        self.timeout = action_timeout_ms
        self.seen: set[tuple[str, str]] = set()  # controls already tried on any screen
        self._reopen: Callable[[], None] | None = None

    def test_screen(
        self,
        browser: BrowserEngine,
        screen: str,
        stop_event: threading.Event | None = None,
        reopen: Callable[[], None] | None = None,
    ) -> list[FormCheck]:
        """`reopen` brings the app back to this screen when closing a control is not enough."""
        self._reopen = reopen
        results: list[FormCheck] = []
        done: set[tuple[str, str]] = set()
        screen_url = browser.page.url
        self.guard.active = True
        try:
            while len(done) < self.max_actions and not (stop_event is not None and stop_event.is_set()):
                try:  # re-collect every time: the previous action may have re-rendered the page
                    controls = browser.page.evaluate(_COLLECT_CONTROLS_JS) or []
                except Exception:  # noqa: BLE001
                    break
                ctl = next(
                    (
                        c
                        for c in controls
                        if (c["kind"], row_label(c["label"])) not in done
                        and _seen_key(c, screen) not in self.seen
                        and self._usable(c)
                    ),
                    None,
                )
                if ctl is None:
                    break
                done.add((ctl["kind"], row_label(ctl["label"])))
                self.seen.add(_seen_key(ctl, screen))
                results.append(self._exercise(browser, ctl, f"{screen} / {ctl['label']}", screen_url))
            browser.page.wait_for_timeout(300)  # let late requests hit the guard before it is released
        finally:
            self.guard.active = False
        return results

    # ----------------------------------------------------------------- helpers
    def _usable(self, ctl: dict[str, Any]) -> bool:
        if ctl["kind"] in ("search", "listbox"):
            return True
        if ctl["kind"] == "checkbox":
            return not _UNSAFE_LABEL_RE.search(ctl["label"])
        if ctl["kind"] == "select":
            return bool(ctl["options"])
        if not is_safe_button(ctl["label"], ctl["popup"]):
            return False
        element = ObservedElement(
            ref="b1",
            tag="button",
            text=ctl["label"],
            accessible_name=ctl["label"],
            attributes={"type": "button", "data-action": ctl["data_action"], "id": ctl["id"]},
        )
        decision = self.safety.validate_tool_call(
            ToolCallRequest(tool_name="click", arguments={"element_ref": "b1"}),
            PageObservation(url="", elements=[element]),
        )
        return decision.allowed and not decision.requires_approval

    def _exercise(self, browser: BrowserEngine, ctl: dict[str, Any], name: str, screen_url: str) -> FormCheck:
        kind = ctl["kind"]
        title = {"search": f"Search box '{name}'", "select": f"Filter '{name}'", "listbox": f"Filter '{name}'", "checkbox": f"Checkbox '{name}'", "button": f"Button '{name}'"}[kind]
        before = (len(browser.console_errors), len(browser.http_errors), len(browser.failed_requests),
                  len(browser.oversized))
        blocked_before = len(self.guard.blocked)
        page = browser.page
        try:
            loc = page.locator(ctl["selector"]).first
            if loc.count() == 0:
                return FormCheck(title, True, "skipped: control disappeared", skipped=True)
            browser._highlight_element(loc, "Try")
            overlays = page.evaluate(_OVERLAY_JS)
            text_before = page.evaluate(_TEXT_JS)
            if kind == "search":
                loc.fill("autotest", timeout=self.timeout)
                self._settle(browser)
                did = "searched for 'autotest'"
            elif kind == "select":
                tried = ctl["options"][:2]
                for value in tried:
                    loc.select_option(value, timeout=self.timeout)
                    self._settle(browser)
                did = f"tried {len(tried)} option(s)"
            elif kind == "checkbox":
                ctl["was_checked"] = loc.is_checked()
                loc.click(timeout=self.timeout)
                self._settle(browser)
                did = "unticked it" if ctl["was_checked"] else "ticked it"
                search = page.get_by_role("button", name=re.compile(r"^\s*search\s*$", re.IGNORECASE))
                if search.count() and search.first.is_visible():
                    search.first.click(timeout=self.timeout)
                    self._settle(browser)
                    did += ", pressed Search"
                did += ", then put it back"
            elif kind == "listbox":
                did = self._pick_option(browser, loc)
            else:
                loc.click(timeout=self.timeout)
                self._settle(browser)
                if page.url != screen_url:
                    did = "opened another page"
                elif page.evaluate(_OVERLAY_JS) > overlays:
                    did = "opened a pop-up"
                elif page.evaluate(_TEXT_JS) != text_before:
                    did = "changed the screen"
                else:
                    did = "no visible effect"
            ok, problem = self._assess(browser, before, blocked_before)
        except Exception as exc:  # noqa: BLE001
            self._reset(browser, ctl, screen_url, force_reload=True)
            if "Timeout" in str(exc):  # covered by another element or animating: not evidence of an app bug
                return FormCheck(title, True, "skipped: could not be clicked (covered by another element)", skipped=True)
            return FormCheck(title, False, f"could not interact: {str(exc).splitlines()[0][:100]}")

        blocked = self.guard.blocked[blocked_before:]
        too_big = len(browser.oversized) > before[3]  # the screen was cut short: start it afresh
        self._reset(browser, ctl, screen_url, force_reload=bool(blocked) or too_big, text_before=text_before)
        if blocked:
            method, url = blocked[0].split(" ", 1)
            path = urlsplit(url).path
            if any(urlsplit(b.split(" ", 1)[1]).path == path for b in self.guard.blocked[:blocked_before]):
                # Apps (e.g. Firestore) keep retrying a refused write: do not pin it on this control.
                note = "a write blocked earlier was seen again (possibly a retry) - still BLOCKED"
            else:
                note = f"tried to save data - BLOCKED ({method} {path[:60]})"
            return FormCheck(title, True, f"{did}; {note}")
        return FormCheck(title, ok, did if ok else f"{did} -> {problem}")

    def _pick_option(self, browser: BrowserEngine, loc: Any) -> str:
        """Open a custom dropdown and choose one other value (the write guard is on)."""
        loc.click(timeout=self.timeout)
        self._settle(browser)
        options = browser.page.locator('[role="option"]:visible')
        if options.count() == 0:  # some combo boxes open only from the keyboard
            loc.press("ArrowDown", timeout=self.timeout)
            self._settle(browser)
        total = options.count()
        for n in range(min(total, 10)):
            option = options.nth(n)
            value = option.inner_text().replace("\u200b", "").strip()
            if not value or option.get_attribute("aria-selected") == "true" or _UNSAFE_LABEL_RE.search(value):
                continue
            option.click(timeout=self.timeout)
            self._settle(browser)
            return f"{total} option(s), picked '{value[:30]}'"
        return f"opened it: {total} option(s), none to pick"

    @staticmethod
    def _settle(browser: BrowserEngine) -> None:
        try:
            browser.page.wait_for_load_state("networkidle", timeout=2000)
        except Exception:  # noqa: BLE001
            pass
        browser.wait_until_loaded()

    def _assess(self, browser: BrowserEngine, before: tuple[int, ...], blocked_before: int) -> tuple[bool, str]:
        if len(self.guard.blocked) > blocked_before:
            return True, ""  # errors shown after we blocked a write are our own doing, not the app's
        if len(browser.oversized) > before[3]:
            return False, (f"Very large reply ({browser.oversized[before[3]]}) cancelled to protect the browser: "
                           "the application sends all rows at once (no paging or limit?)")
        host = (urlsplit(browser.page.url).hostname or "").lower()
        own = lambda s: bool(host) and host in s.lower()  # noqa: E731
        http = [r for r in browser.http_errors[before[1]:] if own(r)]
        net = [r for r in browser.failed_requests[before[2]:] if own(r) and not self.guard.was_blocked(r)]
        console = [c for c in browser.console_errors[before[0]:] if "ERR_FAILED" not in c]
        text = str(browser.page.evaluate(_TEXT_JS))
        if http:
            return False, f"HTTP error: {http[0][:90]}"
        if net:
            return False, f"Failed request: {net[0][:90]}"
        if console:
            return False, f"Console error: {console[0][:260]}"
        match = self.error_re.search(text[:1500])
        if match:
            return False, f"Error text on page ('{match.group(0)}')"
        if len(text) < 5:
            return False, "Blank page"
        return True, ""

    def _return_to_screen(self, browser: BrowserEngine, screen_url: str) -> None:
        if self._reopen is not None:
            self._reopen()
        else:
            browser.navigate(screen_url)

    def _changed(self, browser: BrowserEngine, text_before: str) -> bool:
        """Did the screen's text change? Digits are ignored (clocks, counters)."""
        return re.sub(r"\d+", "", str(browser.page.evaluate(_TEXT_JS))) != re.sub(r"\d+", "", text_before)

    def _reset(
        self,
        browser: BrowserEngine,
        ctl: dict[str, Any],
        screen_url: str,
        force_reload: bool = False,
        text_before: str = "",
    ) -> None:
        """Close pop-ups and return to the screen without saving anything."""
        page = browser.page
        try:
            if ctl["kind"] == "search":
                page.locator(ctl["selector"]).first.fill("", timeout=1500)
            elif ctl["kind"] == "select":
                page.locator(ctl["selector"]).first.select_option(ctl["value"], timeout=1500)
            elif ctl["kind"] == "checkbox" and "was_checked" in ctl:
                page.locator(ctl["selector"]).first.set_checked(ctl["was_checked"], timeout=1500)
        except Exception:  # noqa: BLE001
            pass
        try:
            if force_reload:  # drop any half-saved client state while the guard is still on
                self._return_to_screen(browser, screen_url)
                return
            if page.url != screen_url:
                browser.back()
                if browser.page.url != screen_url:
                    self._return_to_screen(browser, screen_url)
                return
            if ctl["kind"] != "button":
                page.keyboard.press("Escape")
                return
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            if ctl["label"].strip().lower() == "search" and not page.evaluate(_OVERLAY_JS):
                return  # new results are the point of Search: no need to reload the app
            if page.evaluate(_OVERLAY_JS) or self._changed(browser, text_before):
                close = page.locator(_CLOSE_SELECTOR).last
                if close.count():
                    close.click(timeout=1500)
                    page.wait_for_timeout(300)
            if page.evaluate(_OVERLAY_JS) or self._changed(browser, text_before):
                self._return_to_screen(browser, screen_url)  # e.g. an inline editor replaced the view
        except Exception:  # noqa: BLE001
            pass
