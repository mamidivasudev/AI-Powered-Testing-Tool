"""Authenticated Full-App Menu & Tab Smoke Tester."""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlsplit
from uuid import uuid4

from core.agent.form_tester import FormCheck, FormTester
from core.agent import menu_discovery
from core.agent.interaction_tester import InteractionTester, WriteGuard, _UNSAFE_LABEL_RE
from config.settings import AppSettings, REPORTS_DIR, SCREENSHOTS_DIR, STORAGE_DIR
from core.browser.engine import BrowserEngine
from core.models import (
    ExecutionReport,
    ExecutionStatus,
    ExecutionStepRecord,
    Goal,
    GoalStatus,
)
from core.safety.policy import SafetyPolicyEngine

_SKIP_MENU_RE = re.compile(
    r"^\s*(\d+|next(\s+page)?|prev(ious)?(\s+page)?|first|last|close|cancel|dismiss|×|✕)\s*$"
    r"|\b(log\s*out|sign\s*out|logout|signout|exit|delete|remove|drop|truncate|destroy|purge|deactivate|terminate|reset)\b",
    re.IGNORECASE,
)

# Phrases only: a bare "404"/"500" also appears in legitimate content ("$500 revenue", "500 patients").
_PAGE_ERROR_RE = re.compile(
    r"\b(internal server error|something went wrong|page not found|application error|uncaught \w*error"
    r"|(?:http|error|status)\s*[:\-]?\s*(?:404|500|502|503)\b|(?:404|500|502|503)\s*[-:]?\s*(?:not found|server error|bad gateway|service unavailable))",
    re.IGNORECASE,
)

# Menu entries that end the session or mutate data, judged by their target URL as well as their label.
_SKIP_HREF_RE = re.compile(r"(log\s*-?out|sign\s*-?out|signoff|delete|remove|destroy|purge)", re.IGNORECASE)

_COLLECT_MENUS_JS = """
() => {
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

  const selectors = [
    'nav a', 'nav button',
    'header a', 'header button',
    'aside a', 'aside button',
    '[role="navigation"] a', '[role="navigation"] button',
    '[role="menuitem"]', '[role="tab"]',
    '.sidebar a', '.sidebar button',
    'app-sidebar a', 'app-sidebar button',
    '[class*="sidebar"] a', '[class*="sidebar"] button',
    '[class*="menu"] a', '[class*="nav"] a',
    'a[href^="#/"]',
    '.nav-link', '.p-menuitem-link', '.p-tabview-nav-link'
  ].join(', ');

  const seen = new Set();
  const out = [];
  for (const el of document.querySelectorAll(selectors)) {
    const rect = el.getBoundingClientRect();
    const cs = window.getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || rect.width <= 1 || rect.height <= 1) continue;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
    const label = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim().replace(/\\s+/g, ' ');
    if (!label || label.length > 60) continue;
    const href = el.getAttribute('href') || '';
    const key = label.toLowerCase() + '|' + href;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      label,
      href,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute('role') || (el.tagName.toLowerCase() === 'a' ? 'link' : 'button'),
      selector: cssPath(el),
    });
  }
  return out;
}
"""

_INSPECT_SCREEN_JS = """
() => {
  const h = document.querySelector('h1, h2, .page-title, [class*="title"]');
  const heading = h ? (h.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80) : '';
  const bodyText = (document.body ? document.body.innerText : '').trim();
  const tables = document.querySelectorAll('table').length;
  const inputs = document.querySelectorAll('input, select, textarea').length;
  const buttons = document.querySelectorAll('button').length;
  const empty = bodyText.match(
    /no (data|records?|results?|items?) (found|available)|no navigation items|nothing to (show|display)/i);
  return {
    empty: empty ? empty[0] : '',
    title: document.title || '',
    heading,
    text_len: bodyText.length,
    sample: bodyText.slice(0, 600),
    tables,
    inputs,
    buttons,
  };
}
"""


class AuthenticatedMenuExplorer:
    """Logs in (if credentials are supplied) and visits every safe menu/tab to verify health."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()

    @staticmethod
    def _is_safe_menu(label: str, href: str, base_host: str) -> bool:
        if _SKIP_MENU_RE.search(label) or _SKIP_HREF_RE.search(href):
            return False
        if href.startswith(("http://", "https://")):
            h = (urlsplit(href).hostname or "").lower()
            if h and base_host and h != base_host:
                return False
        return True

    @staticmethod
    def _resolve_menu(browser: BrowserEngine, item: dict[str, Any], timeout: int = 3500):  # type: ignore[no-untyped-def]
        """Locate a menu entry afresh: earlier navigation can make a stored selector stale."""
        if item.get("panel"):  # inside a side panel, positions shift as groups open: go by the text
            matches = browser.page.locator(item["panel"]).get_by_text(item["label"], exact=True)
            cand = matches.first
            if cand.count() == 0:
                cand = browser.page.locator(item["selector"]).first
            elif matches.count() > 1:
                # The same label can sit in two places (one covered by another entry): take the one a click reaches.
                for i in range(min(matches.count(), 8)):
                    other = matches.nth(i)
                    try:
                        other.wait_for(state="visible", timeout=300)
                    except Exception:  # noqa: BLE001
                        continue
                    menu_discovery.reveal(browser, other)
                    if menu_discovery.hittable(other):
                        cand = other
                        break
        else:
            cand = browser.page.locator(item["selector"]).first
            if cand.count() == 0 or not cand.is_visible():
                cand = browser.page.get_by_role(item.get("role", "link"), name=item["label"]).first  # type: ignore[arg-type]
        cand.wait_for(state="visible", timeout=timeout)
        menu_discovery.reveal(browser, cand)  # a sidebar parked off-screen has to be opened first
        return cand

    def _reach(self, browser: BrowserEngine, item: dict[str, Any]):  # type: ignore[no-untyped-def]
        """Open whatever hides `item` (side panel, group) by replaying its path, then return its locator."""
        try:
            return self._resolve_menu(browser, item, timeout=1500)
        except Exception:  # noqa: BLE001
            pass
        path = item.get("path", [])
        for pos, step in enumerate(path):
            try:
                self._resolve_menu(browser, item, timeout=300)
                break  # visible now: clicking further groups could close them again
            except Exception:  # noqa: BLE001
                pass
            try:
                following = path[pos + 1] if pos + 1 < len(path) else item
                try:
                    self._resolve_menu(browser, following, timeout=300)
                except Exception:  # noqa: BLE001
                    self._resolve_menu(browser, step, timeout=1500).click(timeout=5000)
                    browser.wait_until_loaded()
            except Exception:  # noqa: BLE001
                break
        return self._resolve_menu(browser, item)

    def _try_auto_login(
        self,
        browser: BrowserEngine,
        username: str,
        password: str,
        secrets: dict[str, str],
        log_fn: Callable[[str], None],
    ) -> tuple[bool, str]:
        """Fill visible login form if username/password are provided and a password field exists."""
        if not username and not password:
            return True, ""
        pw_loc = browser.page.locator('input[type="password"]:visible')
        if pw_loc.count() == 0:
            # SPAs (React/Angular hash routers) render the login form after domcontentloaded.
            try:
                pw_loc.first.wait_for(state="visible", timeout=4000)
            except Exception:  # noqa: BLE001
                return True, ""

        user_loc = browser.page.locator(
            'input[type="email"]:visible, input[name*="user" i]:visible, input[name*="email" i]:visible, '
            'input[id*="user" i]:visible, input[id*="email" i]:visible, input[type="text"]:visible, '
            'input[placeholder*="user" i]:visible, input[placeholder*="email" i]:visible, '
            'input[placeholder*="phone" i]:visible, input[placeholder*="mobile" i]:visible, '
            'input[autocomplete="username"]:visible, input[type="tel"]:visible, '
            'input:not([type]):visible'  # many frameworks leave type off a plain text box
        )
        if username and user_loc.count() > 0:
            browser._highlight_element(user_loc.first, "Fill User")
            user_loc.first.fill(username, timeout=self.settings.execution.action_timeout_ms)
            log_fn(f"[EXPLORE] Filled username ({SafetyPolicyEngine.mask_secrets(username, secrets)})")

        if password:
            browser._highlight_element(pw_loc.first, "Fill Pass")
            pw_loc.first.fill(password, timeout=self.settings.execution.action_timeout_ms)
            log_fn("[EXPLORE] Filled password (***)")

        # Error words already on the page before submitting ("Forgot password? ... wrong") must not count.
        before_words = self._login_error_words(browser)

        submit_loc = browser.page.locator(
            'button[type="submit"]:visible, input[type="submit"]:visible, '
            'button:has-text("Login"):visible, button:has-text("Log in"):visible, button:has-text("Sign in"):visible'
        )
        if submit_loc.count() > 0:
            browser._highlight_element(submit_loc.first, "Login")
            submit_loc.first.click(timeout=self.settings.execution.navigation_timeout_ms)
        else:
            browser.page.keyboard.press("Enter")

        # SPAs sign in over XHR without a navigation, so load states return immediately: wait for the
        # password form itself to go away (or for a new error message to show up).
        deadline = time.monotonic() + max(self.settings.execution.navigation_timeout_ms, 15000) / 1000
        while True:
            browser.page.wait_for_timeout(300)
            try:
                still_on_login = browser.page.locator('input[type="password"]:visible').count() > 0
            except Exception:  # noqa: BLE001 - page is mid-navigation
                still_on_login = True
            if not still_on_login:
                break
            if self._login_error_words(browser) - before_words:
                return False, "Auto-login failed: invalid username or password."
            if time.monotonic() > deadline:
                return False, "Auto-login did not leave the login page (check credentials or blocked scripts/APIs like reCAPTCHA)."

        try:
            browser.page.wait_for_load_state("domcontentloaded", timeout=self.settings.execution.navigation_timeout_ms)
            browser.page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:  # noqa: BLE001
            pass
        browser.wait_until_loaded()  # let the first screen (menus, counters) render
        return True, ""

    @staticmethod
    def _login_error_words(browser: BrowserEngine) -> set[str]:
        try:
            body = browser.page.inner_text("body", timeout=2000)[:1500].lower()
        except Exception:  # noqa: BLE001
            return set()
        return {w for w in ("incorrect", "invalid", "wrong", "failed") if w in body}

    def run(
        self,
        url: str,
        username: str = "",
        password: str = "",
        project_name: str = "Default",
        environment_name: str = "Local",
        session_name: str | None = None,
        stop_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        event_callback: Callable[[dict[str, Any]], None] | None = None,
        deep: bool = False,
        submit_forms: bool = False,
        interact: bool = False,
        manual: Any = None,
    ) -> ExecutionReport:
        """Visit every safe menu/tab. `deep` also exercises each screen's forms (see core/agent/form_tester.py);
        `submit_forms` additionally allows data-changing (non-GET) submits, still subject to the safety policy.
        `interact` also tries in-page openers, search boxes and filters without saving anything (see
        core/agent/interaction_tester.py); it forces `submit_forms` off."""
        run_id = uuid4().hex[:12]
        if manual is not None:
            deep = submit_forms = interact = False
            session_name = None
        started_at = datetime.now().isoformat(timespec="seconds")
        t0 = time.monotonic()
        stop_ev = stop_event or threading.Event()
        pause_ev = pause_event or threading.Event()
        secrets = {k: v for k, v in {"TEST_USERNAME": username, "TEST_PASSWORD": password}.items() if v}

        def emit(ev: dict[str, Any]) -> None:
            if event_callback:
                event_callback(ev)

        def log(msg: str) -> None:
            emit({"type": "log", "text": SafetyPolicyEngine.mask_secrets(msg, secrets)})

        safety = SafetyPolicyEngine(self.settings.execution)
        safety.pin_target(url)
        nav_dec = safety.validate_url(url)
        if not nav_dec.allowed:
            return ExecutionReport(
                run_id=run_id,
                project_name=project_name,
                environment_name=environment_name,
                objective=f"Auto Explore all menus & tabs on {url}",
                url=url,
                status=ExecutionStatus.BLOCKED,
                mode="ai",
                started_at=started_at,
                ended_at=datetime.now().isoformat(timespec="seconds"),
                summary=nav_dec.reason,
            )

        state_path = (STORAGE_DIR / "sessions" / f"{session_name}.json") if session_name else None
        guard = WriteGuard()  # inert unless in-page interaction testing switches it on
        policy_blocked: set[str] = set()  # sub-resources refused by our own asset allow-list
        manual_blocked: set[str] = set()  # requests the User Manual scan refused (writes, other sites)

        def allow_request(req_url: str, method: str, is_nav: bool) -> bool:
            if manual is not None and not manual.allow(req_url, method):
                manual_blocked.add(f"{method} {req_url}")  # our own doing: never blame the page for it
                return False
            if not safety.validate_network_request(req_url, method, is_nav).allowed:
                if not is_nav:
                    policy_blocked.add(f"{method} {req_url}")
                return False
            return guard.allows(req_url, method)
        browser = BrowserEngine(
            config=self.settings.execution,
            request_validator=allow_request,
            load_third_party_visuals=manual is None,
            max_response_bytes=int(self.settings.execution.max_response_mb * 1_000_000),
            channel=manual.channel if manual else None,
            storage_state_path=state_path if (state_path and state_path.exists()) else None,
        )
        def evidence(path):
            return "" if manual else browser.screenshot(path)

        steps_log: list[ExecutionStepRecord] = []
        goals: list[Goal] = []
        screenshots: list[str] = []
        base_host = (urlsplit(url).hostname or "").lower()
        max_menus = max(5, self.settings.execution.max_actions)

        def build_report(status: ExecutionStatus, summary: str) -> ExecutionReport:
            if policy_blocked:  # also on early exits: a blocked script is a common reason login fails
                hosts = sorted({urlsplit(r.split(" ", 1)[-1]).hostname or "?" for r in policy_blocked})
                summary += f" Not loaded because the host is not in Allowed Asset Hosts: {', '.join(hosts[:5])}."
            rep = ExecutionReport(
                run_id=run_id,
                project_name=project_name,
                environment_name=environment_name,
                browser=self.settings.execution.browser_type,
                objective=f"Auto Explore all menus & tabs on {url}",
                url=url,
                status=status,
                mode="ai",
                started_at=started_at,
                ended_at=datetime.now().isoformat(timespec="seconds"),
                duration_seconds=round(time.monotonic() - t0, 2),
                total_actions=len(steps_log),
                goals=goals,
                steps=steps_log,
                console_errors=[
                    SafetyPolicyEngine.mask_secrets(c, secrets)
                    for c in browser.console_errors
                    if not ((policy_blocked or manual_blocked) and "net::ERR_FAILED" in c)
                ],
                failed_requests=[
                    SafetyPolicyEngine.mask_secrets(r, secrets)
                    for r in (*browser.failed_requests, *browser.http_errors)
                    if not guard.was_blocked(r) and r not in policy_blocked and r not in manual_blocked
                ],
                screenshots=[s for s in screenshots if s],
                summary=summary,
            )
            if manual is not None:
                return rep
            REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            (REPORTS_DIR / f"report_{run_id}.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
            return rep

        try:
            browser.start()
            log(f"[EXPLORE] Browser started. Navigating to {url}")
            emit({"type": "timeline", "text": "Explore browser launched", "status": "done"})
            browser.navigate(url)

            if manual:
                manual.before_login(browser.page)
            ok_login, login_err = self._try_auto_login(browser, username, password, secrets, log)
            live_shot = evidence(SCREENSHOTS_DIR / f"{run_id}_home.png")
            if live_shot:
                screenshots.append(live_shot)
            if not ok_login:
                shot = evidence(SCREENSHOTS_DIR / f"{run_id}_fail.png")
                if shot:
                    screenshots.append(shot)
                return build_report(ExecutionStatus.FAIL, login_err)

            if username and password:
                rec = ExecutionStepRecord(
                    step_number=1,
                    phase="ACT",
                    tool_name="login",
                    result_summary=f"[EXPLORE] Logged in -> {browser.page.url}",
                    status="OK",
                    source="ai",
                    url=browser.page.url,
                )
                steps_log.append(rec)
                emit(
                    {
                        "type": "step",
                        "step_number": 1,
                        "label": rec.result_summary,
                        "actions": len(steps_log),
                        "passed_goals": 0,
                        "total_goals": 0,
                        "duration": round(time.monotonic() - t0, 1),
                        "screenshot": live_shot,
                        "url": browser.page.url,
                    }
                )

            if manual:
                manual.after_login(browser.page)
            # Discover post-login menus & tabs
            queue: list[dict[str, Any]] = []
            visited_keys: set[str] = set()
            tile_count = 0
            empty_screens: list[str] = []

            def fresh(found: list[dict[str, Any]], tile: bool = False, side: bool = False) -> list[dict[str, Any]]:
                """Safe entries not queued yet."""
                nonlocal tile_count
                out = []
                for entry in found:
                    label = str(entry.get("label", "")).strip()
                    href = str(entry.get("href", "")).strip()
                    key = f"{label.lower()}|{href}"
                    if key in visited_keys or not self._is_safe_menu(label, href, base_host):
                        continue
                    # Tiles are guessed from layout, so hold them to the stricter button rules.
                    if manual and not side and _UNSAFE_LABEL_RE.search(label):  # a side-list entry is a page name; see below
                        continue
                    if tile and (_UNSAFE_LABEL_RE.search(label) or tile_count >= 25):
                        continue
                    # In a side list a lone action word ("Approve") is a command, not a page.
                    if side and len(label.split()) == 1 and _UNSAFE_LABEL_RE.search(label):
                        continue
                    visited_keys.add(key)
                    tile_count += tile
                    out.append(entry)
                return out

            queue += fresh(browser.page.evaluate(_COLLECT_MENUS_JS) or [])
            queue += fresh(menu_discovery.tiles(browser), tile=True)
            queue += fresh(menu_discovery.side_list(browser), side=True)
            panel_items = fresh(menu_discovery.open_side_menu(browser))
            if panel_items:
                log(f"[EXPLORE] Opened the side menu: {len(panel_items)} item(s).")
                queue += panel_items
                browser.page.keyboard.press("Escape")  # do not leave it covering the first screen
                browser.page.wait_for_timeout(300)

            if not queue:
                shot = evidence(SCREENSHOTS_DIR / f"{run_id}_incomplete.png")
                if shot:
                    screenshots.append(shot)
                return build_report(ExecutionStatus.INCOMPLETE, "No clickable menus or tabs found after login.")

            log(f"[EXPLORE] Found {len(queue)} menu/tab item(s). Visiting up to {max_menus}...")
            idx = 0
            clean_count = 0
            err_count = 0
            menus_done = 0
            form_checks = 0
            form_skips = 0
            interactions = 0
            if interact:
                submit_forms = False
            clicker = (
                InteractionTester(
                    safety, guard, _PAGE_ERROR_RE, action_timeout_ms=self.settings.execution.action_timeout_ms
                )
                if interact
                else None
            )
            tester = (
                FormTester(
                    safety,
                    _PAGE_ERROR_RE,
                    submit_forms=submit_forms,
                    action_timeout_ms=self.settings.execution.action_timeout_ms,
                )
                if deep
                else None
            )

            def reopen(chain: list[dict[str, Any]]) -> None:
                """Fresh start page (logging in again if the session was lost), then click down `chain`."""
                browser.navigate(url)
                self._try_auto_login(browser, username, password, secrets, lambda _m: None)
                if chain:
                    try:
                        self._reach(browser, {**chain[-1], "path": chain[:-1]}).click(timeout=5000)
                        browser.wait_until_loaded()
                    except Exception:  # noqa: BLE001
                        pass

            def run_screen_checks(screen: str, reopen_screen: Callable[[], None] | None = None) -> None:
                """Exercise forms (deep) and safe in-page controls (interact) on the current screen."""
                nonlocal clean_count, err_count, form_checks, form_skips, interactions
                found: list[tuple[str, FormCheck]] = []
                if tester is not None:
                    found += [("F", c) for c in tester.test_screen(browser, screen, stop_ev)]
                if clicker is not None:
                    found += [("I", c) for c in clicker.test_screen(browser, screen, stop_ev, reopen_screen)]
                for kind, chk in found:
                    if chk.skipped:
                        form_skips += 1
                    else:
                        if kind == "F":
                            form_checks += 1
                            number = form_checks
                        else:
                            interactions += 1
                            number = interactions
                        if chk.ok:
                            clean_count += 1
                        else:
                            err_count += 1
                        goals.append(
                            Goal(
                                goal_id=f"{kind}{number}",
                                description=chk.label,
                                expected_result="Behaves correctly without errors",
                                actual_result=chk.detail,
                                status=GoalStatus.COMPLETED if chk.ok else GoalStatus.FAILED,
                            )
                        )
                    frec = ExecutionStepRecord(
                        step_number=len(steps_log) + 1,
                        phase="ACT",
                        tool_name="form_test" if kind == "F" else "interaction",
                        arguments={"screen": screen},
                        result_summary=f"[EXPLORE] {chk.label} -> {chk.detail}",
                        status="OK" if chk.ok else "ERROR",
                        source="ai",
                        url=browser.page.url,
                    )
                    steps_log.append(frec)
                    log(f"Step {frec.step_number}: {frec.result_summary}")
                    emit(
                        {
                            "type": "step",
                            "step_number": frec.step_number,
                            "label": frec.result_summary,
                            "ok": chk.ok,
                            "actions": len(steps_log),
                            "passed_goals": clean_count,
                            "total_goals": len(goals),
                            "duration": round(time.monotonic() - t0, 1),
                            "screenshot": "",
                            "url": browser.page.url,
                        }
                    )

            if tester is not None:
                log(f"[EXPLORE] Deep mode: testing forms ({'incl. submitting sample data' if submit_forms else 'no data-changing submits'}).")
            if clicker is not None:
                log("[EXPLORE] Trying in-page buttons, search boxes and filters (nothing is saved).")
            if tester is not None or clicker is not None:
                run_screen_checks("Home", lambda: reopen([]))
            while idx < len(queue) and menus_done < max_menus:
                if pause_ev.is_set() and not stop_ev.is_set():
                    emit({"type": "status", "text": "Explore paused..."})
                    while pause_ev.is_set() and not stop_ev.is_set():
                        time.sleep(0.2)
                if stop_ev.is_set():
                    return build_report(ExecutionStatus.CANCELLED, "Cancelled by user")

                if manual and manual.full:
                    manual.note("Page limit reached. Some menus may remain.")
                    break
                item = queue[idx]
                idx += 1
                menus_done += 1
                lbl = item["label"]
                sel = item["selector"]
                g_id = f"M{idx}"
                before_con = len(browser.console_errors)
                before_net = len(browser.failed_requests)
                before_http = len(browser.http_errors)
                before_big = len(browser.oversized)

                step_ok = True
                detail = ""
                opens_new_tab = False
                only_expanded = False
                fresh_start = False  # this menu already got a reloaded page: one reload is all it gets
                try:
                    try:
                        loc = self._reach(browser, item)
                    except Exception:  # noqa: BLE001
                        # An earlier action replaced the view that held this item: start over and walk back.
                        reopen(item.get("path", []))
                        fresh_start = True
                        loc = self._reach(browser, item)
                    if not menu_discovery.close_popup(browser, loc):
                        reopen(item.get("path", []))  # the pop-up will not close: start over and walk back
                        fresh_start = True
                        loc = self._reach(browser, item)
                    menu_discovery.reveal(browser, loc)  # closing a pop-up can slide the sidebar shut again
                    browser._highlight_element(loc, f"Menu: {lbl[:18]}")
                    url_before = browser.page.url
                    # Known up front for links: the new tab itself can register late on a busy machine.
                    blank_link = bool(loc.evaluate("el => el.closest('a')?.target === '_blank'"))
                    try:
                        try:
                            loc.click(timeout=min(8000, self.settings.execution.navigation_timeout_ms))
                        except Exception:  # noqa: BLE001
                            # Another entry of the SAME menu (sliding or overlapping groups) lies over this one: the
                            # pointer cannot reach it, the entry itself still answers a click.
                            if not loc.evaluate(
                                "el => { const r = el.getBoundingClientRect();"
                                " const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
                                " let box = el.closest('ul'); while (box && box.parentElement && box.parentElement.closest('ul')) box = box.parentElement.closest('ul');"
                                " box = el.closest('nav,aside,[class*=sidebar],[class*=sidenav]') || box;"
                                " if (!top || !box || !box.contains(top)) return false;"
                                " (el.closest('a,button,[role=menuitem],li') || el).click(); return true; }"):
                                raise
                            browser.page.wait_for_timeout(400)
                    except Exception:  # noqa: BLE001
                        # A post-login modal / cookie banner may overlay the menu: dismiss once and retry.
                        browser.page.keyboard.press("Escape")
                        browser.page.wait_for_timeout(300)
                        if manual and not fresh_start:
                            # Second try from a fresh page: reload, sign in, open the menu groups again, click once more.
                            reopen(item.get("path", []))
                        loc = self._reach(browser, item)
                        menu_discovery.reveal(browser, loc)
                        loc.click(timeout=self.settings.execution.navigation_timeout_ms)
                    try:
                        browser.page.wait_for_load_state("domcontentloaded", timeout=5000)
                    except Exception:  # noqa: BLE001
                        pass
                    clicked_at = time.monotonic()
                    loaded = browser.wait_until_loaded()
                    waited = time.monotonic() - clicked_at

                    # Close popups/new tabs a menu may have opened so `browser.page` stays the app page.
                    ctx = browser._context
                    if ctx is not None:
                        opens_new_tab = blank_link or len(ctx.pages) > 1
                        for extra in ctx.pages[1:]:
                            try:
                                if manual:
                                    manual.popup(extra, lbl)
                                browser.close_tab(extra)
                            except Exception:  # noqa: BLE001
                                pass
                    left_host = ""
                    cur_host = (urlsplit(browser.page.url).hostname or "").lower()
                    if base_host and cur_host and cur_host != base_host:
                        left_host = cur_host
                        browser.back()
                        browser.page.wait_for_timeout(400)

                    info = browser.page.evaluate(_INSPECT_SCREEN_JS)
                    new_con = browser.console_errors[before_con:]
                    own_host = lambda s: bool(base_host) and base_host in s.lower()  # noqa: E731
                    new_http = [r for r in browser.http_errors[before_http:] if own_host(r)]
                    new_net = [
                        r
                        for r in browser.failed_requests[before_net:]
                        if own_host(r) and not guard.was_blocked(r) and r not in policy_blocked
                        and r not in manual_blocked
                    ]
                    sample = str(info.get("sample", ""))
                    if left_host:
                        step_ok = False
                        detail = f"Menu navigated away from the application to '{left_host}'"
                    elif int(info.get("text_len", 0)) < 5:
                        step_ok = False
                        detail = "Blank page rendered"
                    elif browser.oversized[before_big:]:
                        step_ok = False
                        detail = (f"Very large reply ({browser.oversized[before_big]}) cancelled to protect the "
                                  "browser: the application sends all rows at once (no paging or limit?)")
                    elif _PAGE_ERROR_RE.search(sample):
                        m = _PAGE_ERROR_RE.search(sample)
                        step_ok = False
                        detail = f"Error text on page ('{m.group(0)}')" if m else "Page error"
                    elif new_http:
                        step_ok = False
                        detail = f"HTTP error: {new_http[0][:90]}"
                    elif new_net:
                        step_ok = False
                        detail = f"Failed request: {new_net[0][:90]}"
                    elif new_con and not any("ERR_FAILED" in c for c in new_con):
                        step_ok = False
                        detail = f"Console error: {new_con[0][:260]}"
                    elif opens_new_tab:
                        detail = "Opens in a new browser tab (closed without testing its content)"
                    else:
                        head = info.get("heading") or info.get("title") or browser.page.url
                        detail = (
                            f"{head} ({info.get('tables', 0)} tables, "
                            f"{info.get('inputs', 0)} inputs, {info.get('buttons', 0)} buttons)"
                        )

                    # Discover newly revealed sub-tabs on this screen and visit them right away (depth-first)
                    if not loaded:
                        detail += f" (a loading indicator was still showing after {waited:.0f}s)"
                    elif waited >= 3:
                        detail += f" (took {waited:.1f}s to load)"
                    same_page = browser.page.url == url_before
                    sub_items: list[dict[str, Any]] = []
                    if item.get("panel") and same_page:  # a group in the side menu just unfolded
                        sub_items = [
                            {**s, "panel": item["panel"]}
                            for s in fresh(menu_discovery.clickables(browser, item["panel"]))
                        ]
                        if sub_items and step_ok:
                            only_expanded = True
                            detail = f"Opened a menu group with {len(sub_items)} item(s)"
                    sub_items += fresh(browser.page.evaluate(_COLLECT_MENUS_JS) or [])
                    sub_items += fresh(menu_discovery.tiles(browser), tile=True)
                    sub_items += fresh(menu_discovery.side_list(browser), side=True)
                    for sub in sub_items:
                        sub["path"] = [*item.get("path", []), item]
                    if info.get("empty") and step_ok and not only_expanded and not opens_new_tab:
                        empty_screens.append(lbl)
                        detail += f" (shows '{info['empty']}')"
                    if item.get("panel") and not same_page and not sub_items:
                        browser.page.keyboard.press("Escape")  # close a panel left over the new screen
                        browser.page.wait_for_timeout(300)
                    if sub_items:
                        queue[idx:idx] = sub_items
                except Exception as exc:  # noqa: BLE001
                    step_ok = False
                    detail = str(exc).splitlines()[0][:120]

                if step_ok:
                    clean_count += 1
                else:
                    err_count += 1

                goals.append(
                    Goal(
                        goal_id=g_id,
                        description=f"Open menu/tab '{lbl}'",
                        expected_result=f"'{lbl}' loads cleanly",
                        actual_result=detail,
                        status=GoalStatus.COMPLETED if step_ok else GoalStatus.FAILED,
                    )
                )
                rec = ExecutionStepRecord(
                    step_number=len(steps_log) + 1,
                    phase="ACT",
                    tool_name="click",
                    arguments={"menu": lbl, "locator": sel},
                    result_summary=f"[EXPLORE] {lbl} -> {detail}",
                    status="OK" if step_ok else "ERROR",
                    source="ai",
                    url=browser.page.url,
                )
                steps_log.append(rec)
                log(f"Step {rec.step_number}: {rec.result_summary}")
                if manual:
                    if step_ok and not opens_new_tab and not only_expanded and loaded:
                        manual.capture(browser.page, [i["label"] for i in item.get("path", [])] + [lbl])
                    elif not step_ok or not loaded or opens_new_tab:
                        manual.skipped([i["label"] for i in item.get("path", [])] + [lbl], detail, opens_new_tab)
                live_shot = evidence(SCREENSHOTS_DIR / f"{run_id}_menu_{menus_done:04d}.png")
                if live_shot:
                    screenshots.append(live_shot)
                emit(
                    {
                        "type": "step",
                        "step_number": rec.step_number,
                        "label": rec.result_summary,
                        "actions": len(steps_log),
                        "ok": step_ok,
                        "passed_goals": clean_count,
                        "total_goals": len(goals),
                        "duration": round(time.monotonic() - t0, 1),
                        "screenshot": live_shot,
                        "url": browser.page.url,
                    }
                )
                if (
                    step_ok
                    and not opens_new_tab  # the screen behind is the previous one: do not test it twice
                    and not only_expanded
                    and (tester is not None or clicker is not None)
                    and not stop_ev.is_set()
                ):
                    current = item
                    run_screen_checks(lbl, lambda: reopen([*current.get("path", []), current]))
                if self.settings.execution.replay_step_delay_sec > 0 and not stop_ev.is_set():
                    stop_ev.wait(self.settings.execution.replay_step_delay_sec)

            if manual and idx < len(queue):
                manual.note("Scan limit reached. Some menus remain.")
            final_status = ExecutionStatus.PASS if err_count == 0 else ExecutionStatus.FAIL
            end_shot = evidence(
                SCREENSHOTS_DIR / f"{run_id}_{'pass' if final_status == ExecutionStatus.PASS else 'fail'}.png"
            )
            if end_shot:
                screenshots.append(end_shot)
            summary = f"Explored {menus_done} menu(s)/tab(s): {clean_count} clean, {err_count} with issues."
            if tester is not None:
                summary += f" Form checks run: {form_checks} ({form_skips} skipped by safety/policy)."
            if clicker is not None:
                summary += f" In-page controls tried: {interactions}."
                if guard.blocked:
                    summary += f" {len(guard.blocked)} data-changing request(s) blocked."
            if empty_screens:
                summary += f" Screens showing no data (check if expected): {', '.join(empty_screens[:15])}."
            return build_report(final_status, summary)
        except Exception as exc:  # noqa: BLE001
            shot = evidence(SCREENSHOTS_DIR / f"{run_id}_fail.png")
            if shot:
                screenshots.append(shot)
            return build_report(ExecutionStatus.ERROR, f"Explore error: {exc}")
        finally:
            browser.close()
