"""Deterministic, safety-gated form testing used by Auto Explore Menus' deep mode.

For every non-destructive form on a screen it runs up to three checks (no LLM involved):

1. **Empty submit**  - required fields must block it (browser validation) or the server must answer without errors.
2. **Format validation** - malformed e-mail / URL / out-of-range numbers must be rejected by the field itself.
3. **Valid submit**  - generic sample data is submitted and the result is checked for HTTP errors, console errors,
   error pages and blank pages. A validation message from the app is *not* a failure (sample data is generic).

Anything that would change data (non-GET forms) only runs when ``submit_forms`` is explicitly enabled, and every
submit click first passes through ``SafetyPolicyEngine`` (destructive / read-only / approval rules).
Password, file-upload and destructive forms are never touched.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from core.browser.engine import BrowserEngine
from core.models import ObservedElement, PageObservation, ToolCallRequest
from core.safety.policy import SafetyPolicyEngine

_CSS_PATH_JS = """
function cssPath(el) {
  const parts = [];
  let cur = el;
  while (cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'html') {
    // Some apps repeat an id: use it only when it names this one element.
    if (cur.id && /^[a-zA-Z_][\\w-]*$/.test(cur.id) && document.querySelectorAll('#' + cur.id).length === 1) {
      parts.unshift('#' + cur.id); break;
    }
    let idx = 1, sib = cur.previousElementSibling;
    while (sib) { if (sib.tagName === cur.tagName) idx++; sib = sib.previousElementSibling; }
    parts.unshift(cur.tagName.toLowerCase() + ':nth-of-type(' + idx + ')');
    cur = cur.parentElement;
  }
  return parts.join(' > ');
}
"""

_COLLECT_FORMS_JS = (
    "() => {"
    + _CSS_PATH_JS
    + """
  const shown = (el) => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 1 && r.height > 1;
  };
  const out = [];
  document.querySelectorAll('form').forEach((f, index) => {
    if (!shown(f)) return;
    const fields = [];
    f.querySelectorAll('input, select, textarea').forEach((el) => {
      const tag = el.tagName.toLowerCase();
      const type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : tag;
      if (['submit', 'button', 'reset', 'image'].includes(type)) return;
      if (type !== 'hidden' && !shown(el) && !['checkbox', 'radio'].includes(type)) return;
      let label = '';
      if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) label = l.innerText; }
      if (!label && el.closest('label')) label = el.closest('label').innerText;
      label = (label || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.name || el.id || type).trim().replace(/\\s+/g, ' ').slice(0, 60);
      fields.push({
        selector: cssPath(el), tag, type, name: el.name || el.id || '', label,
        required: !!el.required, disabled: !!el.disabled, readonly: !!el.readOnly,
        pattern: el.getAttribute('pattern') || '',
        maxlength: el.maxLength > 0 ? el.maxLength : 0,
        min: el.getAttribute('min') || '', max: el.getAttribute('max') || '',
        options: tag === 'select' ? Array.from(el.options).map(o => ({value: o.value, disabled: o.disabled})) : [],
      });
    });
    const sub = f.querySelector('button[type=submit], input[type=submit], button:not([type])');
    out.push({
      index, id: f.getAttribute('id') || '', selector: cssPath(f),  // NOT f.id: an <input name=id> shadows it
      action: f.getAttribute('action') || '', method: (f.getAttribute('method') || 'get').toLowerCase(),
      novalidate: f.hasAttribute('novalidate'), fields,
      submit: sub ? {
        selector: cssPath(sub), tag: sub.tagName.toLowerCase(),
        text: ((sub.innerText || sub.value || '') + '').trim().slice(0, 60),
        disabled: !!sub.disabled, data_action: sub.getAttribute('data-action') || '',
        id: sub.id || '', name: sub.getAttribute('name') || '',
      } : null,
    });
  });
  return out;
}"""
)

_OUTCOME_JS = """
() => {
  const body = document.body ? document.body.innerText.trim() : '';
  const m = document.querySelector('[role=alert], .alert, .error, .success, .toast, .msg, #message');
  return {text_len: body.length, sample: body.slice(0, 600),
          message: m ? (m.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 120) : ''};
}
"""


@dataclass
class FormCheck:
    """One form check outcome (``skipped`` checks are informational and never count as pass/fail)."""

    label: str
    ok: bool
    detail: str
    skipped: bool = False


# --------------------------------------------------------------------------- pure helpers (unit-testable)
def form_label(form: dict[str, Any]) -> str:
    sub = form.get("submit") or {}
    return form.get("id") or (sub.get("text") or "") or form.get("action") or f"form #{form.get('index', 0) + 1}"


def skip_reason(form: dict[str, Any]) -> str | None:
    """Why a form must never be exercised automatically, or None if it may be tested."""
    types = {f["type"] for f in form["fields"]}
    if "password" in types:
        return "contains a password field (login / change-password forms are not exercised)"
    if "file" in types:
        return "contains a file upload"
    if not form.get("submit"):
        return "no submit button"
    if not [f for f in form["fields"] if f["type"] != "hidden"]:
        return "no user-editable fields"
    return None


def sample_value(field: dict[str, Any]) -> str | bool | None:
    """Generic, clearly synthetic value for a field (bool for checkbox/radio, None = leave untouched)."""
    ftype = field["type"]
    hint = f"{field.get('name', '')} {field.get('label', '')}".lower()
    if field.get("disabled") or field.get("readonly") or ftype in ("hidden", "file", "password", "range", "color"):
        return None
    if ftype in ("checkbox", "radio"):
        return bool(field.get("required") or re.search(r"consent|agree|terms|accept", hint))
    if ftype == "select":
        for opt in field.get("options", []):
            if opt["value"] and not opt["disabled"]:
                return opt["value"]
        return None
    if ftype == "email" or "email" in hint:
        return "qa.autotest@example.com"
    if ftype == "url":
        return "https://example.com"
    if ftype == "date":
        return "2025-01-15"
    if ftype == "time":
        return "10:30"
    if ftype == "datetime-local":
        return "2025-01-15T10:30"
    if ftype == "month":
        return "2025-01"
    if ftype == "number":
        lo, hi = field.get("min", ""), field.get("max", "")
        try:
            if lo != "":
                return str(int(float(lo)))
            if hi != "" and float(hi) < 1:
                return str(int(float(hi)))
        except ValueError:
            pass
        return "30" if "age" in hint else "1"
    if ftype == "tel" or re.search(r"phone|mobile|tel\b", hint):
        return "9876543210"
    if re.search(r"zip|postal|pin\s?code", hint):
        return "560001"
    value = "QA AutoTest" if re.search(r"name", hint) else "AutoTest value"
    if field.get("maxlength"):
        value = value[: int(field["maxlength"])]
    return value


def invalid_value(field: dict[str, Any]) -> str | None:
    """A value the browser itself must reject for this field type, or None when no such value exists."""
    ftype = field["type"]
    if field.get("disabled") or field.get("readonly"):
        return None
    if ftype == "email":
        return "not-an-email"
    if ftype == "url":
        return "not a url"
    if ftype == "number":
        try:
            if field.get("max", "") != "":
                return str(int(float(field["max"])) + 1)
            if field.get("min", "") != "":
                return str(int(float(field["min"])) - 1)
        except ValueError:
            return None
    return None


class FormTester:
    """Runs the form checks on whatever screen the browser is currently showing."""

    def __init__(
        self,
        safety: SafetyPolicyEngine,
        error_re: re.Pattern[str],
        submit_forms: bool = False,
        max_forms: int = 3,
        action_timeout_ms: int = 5000,
    ) -> None:
        self.safety = safety
        self.error_re = error_re
        self.submit_forms = submit_forms
        self.max_forms = max_forms
        self.timeout = action_timeout_ms

    # ----------------------------------------------------------------- public
    def test_screen(
        self, browser: BrowserEngine, screen: str, stop_event: threading.Event | None = None
    ) -> list[FormCheck]:
        results: list[FormCheck] = []
        try:
            forms = browser.page.evaluate(_COLLECT_FORMS_JS) or []
        except Exception:  # noqa: BLE001
            return results
        screen_url = browser.page.url
        tested = 0
        for pos in range(len(forms)):
            if tested >= self.max_forms or (stop_event is not None and stop_event.is_set()):
                break
            try:  # the DOM may have changed after the previous form's submit: look the form up again
                current = browser.page.evaluate(_COLLECT_FORMS_JS) or []
            except Exception:  # noqa: BLE001
                break
            if pos >= len(current):
                break
            form = current[pos]
            name = f"{screen} / {form_label(form)}"
            reason = skip_reason(form)
            if reason:
                results.append(FormCheck(f"Form '{name}'", True, f"skipped: {reason}", skipped=True))
                continue
            tested += 1
            try:
                results.extend(self._run_form(browser, form, name, screen_url, stop_event))
            except Exception as exc:  # noqa: BLE001 - one broken form must not abort the whole crawl
                results.append(FormCheck(f"Form '{name}'", False, f"test crashed: {str(exc).splitlines()[0][:100]}"))
            self._restore(browser, screen_url)
        return results

    # ---------------------------------------------------------------- per form
    def _submit_gate(self, form: dict[str, Any]) -> tuple[bool, str]:
        sub = form["submit"]
        el = ObservedElement(
            ref="s1",
            tag=sub["tag"],
            text=sub["text"],
            accessible_name=sub["text"],
            attributes={
                "type": "submit",
                "data-action": sub["data_action"],
                "id": sub["id"],
                "name": sub["name"],
                "form-action": form["action"],
            },
        )
        decision = self.safety.validate_tool_call(
            ToolCallRequest(tool_name="click", arguments={"element_ref": "s1"}),
            PageObservation(url="", elements=[el]),
        )
        if not decision.allowed:
            return False, decision.reason
        if decision.requires_approval:
            return False, "needs human approval, which is unavailable in an unattended explore"
        return True, ""

    def _run_form(
        self,
        browser: BrowserEngine,
        form: dict[str, Any],
        name: str,
        screen_url: str,
        stop_event: threading.Event | None,
    ) -> list[FormCheck]:
        checks: list[FormCheck] = []
        gate_ok, gate_reason = self._submit_gate(form)
        if not gate_ok:
            return [FormCheck(f"Form '{name}'", True, f"skipped (safety policy): {gate_reason}", skipped=True)]
        is_get = form["method"] == "get"
        may_send = is_get or self.submit_forms
        required = [f for f in form["fields"] if f["required"] and not f["disabled"]]
        browser_blocks_empty = bool(required) and not form["novalidate"]

        # 1. format validation (client side only, nothing is sent)
        if not form["novalidate"]:
            for field in form["fields"]:
                bad = invalid_value(field)
                if bad is None:
                    continue
                accepted = browser.page.evaluate(
                    "([s, v]) => { const e = document.querySelector(s); const old = e.value;"
                    " e.value = v; const ok = e.checkValidity(); e.value = old; return ok; }",
                    [field["selector"], bad],
                )
                checks.append(
                    FormCheck(
                        f"Form '{name}': '{field['label']}' rejects invalid {field['type']}",
                        not accepted,
                        f"'{bad}' was rejected" if not accepted else f"'{bad}' was ACCEPTED by the field",
                    )
                )

        # 2. empty submit
        if stop_event is not None and stop_event.is_set():
            return checks
        if browser_blocks_empty or may_send:
            checks.append(self._check_empty(browser, form, name, screen_url, browser_blocks_empty))
            self._restore(browser, screen_url)
        else:
            checks.append(FormCheck(f"Form '{name}': empty submit", True, "skipped: POST forms need --submit-forms", skipped=True))

        # 3. valid submit
        if stop_event is not None and stop_event.is_set():
            return checks
        if may_send:
            checks.append(self._check_valid_submit(browser, form, name, screen_url))
        else:
            checks.append(
                FormCheck(f"Form '{name}': valid submit", True, "skipped: POST forms need --submit-forms", skipped=True)
            )
        return checks

    # ------------------------------------------------------------------ checks
    def _check_empty(
        self, browser: BrowserEngine, form: dict[str, Any], name: str, screen_url: str, browser_blocks: bool
    ) -> FormCheck:
        label = f"Form '{name}': empty submit"
        self._fill_form(browser, form, empty=True)
        before = self._counters(browser)
        err = self._click_submit(browser, form)
        if err:
            return FormCheck(label, True, f"skipped: {err}", skipped=True)
        ok, detail = self._assess(browser, before)
        if not ok:
            return FormCheck(label, False, detail)
        if browser_blocks:
            invalid = browser.page.evaluate(
                "(s) => { const f = document.querySelector(s); return f ? f.querySelectorAll(':invalid').length : 0; }",
                form["selector"],
            )
            return FormCheck(label, True, f"{invalid} required field(s) blocked the empty submit")
        return FormCheck(label, True, f"empty submit handled without errors{(' - ' + detail) if detail else ''}")

    def _check_valid_submit(self, browser: BrowserEngine, form: dict[str, Any], name: str, screen_url: str) -> FormCheck:
        label = f"Form '{name}': valid submit"
        self._fill_form(browser, form, empty=False)
        before = self._counters(browser)
        err = self._click_submit(browser, form)
        if err:
            return FormCheck(label, True, f"skipped: {err}", skipped=True)
        ok, detail = self._assess(browser, before)
        if not ok:
            return FormCheck(label, False, detail)
        return FormCheck(label, True, f"submitted sample data without errors{(' - app replied: ' + detail) if detail else ''}")

    # ----------------------------------------------------------------- helpers
    def _fill_form(self, browser: BrowserEngine, form: dict[str, Any], empty: bool) -> None:
        seen_radio: set[str] = set()
        for field in form["fields"]:
            if field["disabled"] or field["readonly"] or field["type"] in ("hidden", "file", "password"):
                continue
            loc = browser.page.locator(field["selector"]).first
            try:
                if loc.count() == 0:  # page is not showing the form (anymore): fail fast, never wait 30s
                    continue
                if field["type"] in ("checkbox", "radio"):
                    want = False if empty else bool(sample_value(field))
                    if field["type"] == "radio":
                        if empty or field["name"] in seen_radio:
                            continue
                        seen_radio.add(field["name"])
                        want = True
                    loc.set_checked(want, timeout=2000)
                elif field["type"] == "select":
                    value = "" if empty else sample_value(field)
                    if value is not None:
                        loc.select_option(value if value else "", timeout=2000)
                else:
                    value = "" if empty else sample_value(field)
                    if value is not None:
                        loc.fill(str(value), timeout=2000)
            except Exception:  # noqa: BLE001 - custom widgets may not be fillable; the check still runs
                continue

    def _click_submit(self, browser: BrowserEngine, form: dict[str, Any]) -> str:
        """Click submit; returns an error string when it could not be clicked."""
        btn = browser.page.locator(form["submit"]["selector"]).first
        try:
            if btn.count() == 0:
                return "submit button is no longer on the page"
            for _ in range(15):  # some apps enable the button a moment after load
                if btn.is_enabled(timeout=2000):
                    break
                browser.page.wait_for_timeout(200)
            else:
                return "submit button stays disabled"
            browser._highlight_element(btn, "Form submit")
            btn.click(timeout=self.timeout)
        except Exception as exc:  # noqa: BLE001
            return f"could not click submit ({str(exc).splitlines()[0][:80]})"
        try:
            browser.page.wait_for_load_state("domcontentloaded", timeout=5000)
            browser.page.wait_for_load_state("networkidle", timeout=2500)
        except Exception:  # noqa: BLE001
            pass
        browser.page.wait_for_timeout(500)
        return ""

    @staticmethod
    def _counters(browser: BrowserEngine) -> tuple[int, int, int]:
        return len(browser.console_errors), len(browser.http_errors), len(browser.failed_requests)

    def _assess(self, browser: BrowserEngine, before: tuple[int, int, int]) -> tuple[bool, str]:
        """(ok, app_message). ok=False carries the failure reason in the second item."""
        host = (urlsplit(browser.page.url).hostname or "").lower()
        own = lambda s: bool(host) and host in s.lower()  # noqa: E731
        new_http_all = [r for r in browser.http_errors[before[1]:] if own(r)]
        # 4xx = the app rejected generic sample/empty data (valid behaviour); only 5xx means the server broke.
        new_http = [r for r in new_http_all if r.split(" ", 1)[0].startswith("5")]
        rejected = [r for r in new_http_all if not r.split(" ", 1)[0].startswith("5")]
        new_net = [r for r in browser.failed_requests[before[2]:] if own(r)]
        new_con = [c for c in browser.console_errors[before[0]:] if "ERR_FAILED" not in c]
        info = browser.page.evaluate(_OUTCOME_JS)
        if new_http:
            return False, f"HTTP error: {new_http[0][:90]}"
        if new_net:
            return False, f"Failed request: {new_net[0][:90]}"
        match = self.error_re.search(str(info.get("sample", "")))
        if match:
            return False, f"Error text on page ('{match.group(0)}')"
        if int(info.get("text_len", 0)) < 5:
            return False, "Blank page after submit"
        if new_con:
            return False, f"Console error: {new_con[0][:90]}"
        message = str(info.get("message", ""))
        if rejected:
            status = rejected[0].split(" ", 1)[0]
            message = f"rejected with HTTP {status}" + (f" ({message})" if message else "")
        return True, message

    @staticmethod
    def _restore(browser: BrowserEngine, screen_url: str) -> None:
        """Return to the screen under test with a fresh GET (never reload(): that would re-POST a result page).

        A form often posts to the very URL it was served from, so comparing URLs cannot tell whether the page changed."""
        try:
            browser.navigate(screen_url)
        except Exception:  # noqa: BLE001
            pass
