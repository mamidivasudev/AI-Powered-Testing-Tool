"""Playwright browser engine with isolated contexts, multi-tab/iframe support, and safe actions."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Frame,
    Locator,
    Page,
    Playwright,
    sync_playwright,
)

from config.settings import ExecutionConfig


# [is a loading indicator visible, rough content size]
_LOADING_JS = """() => {
  const sel = '[aria-busy=true], [role=progressbar]:not([aria-valuenow]), .MuiCircularProgress-indeterminate,'
    + ' .MuiLinearProgress-indeterminate, .MuiSkeleton-root, .ant-spin-spinning, .spinner, .loader,'
    + ' .loading, .skeleton, .animate-spin';
  const busy = [...document.querySelectorAll(sel)].some(
    (e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden');
  const body = document.body;
  return [busy, body ? body.innerText.length + ':' + body.getElementsByTagName('*').length : ''];
}"""


class BrowserEngine:
    """Manages an isolated Playwright browser session for a single test run."""

    def __init__(
        self,
        config: ExecutionConfig | None = None,
        url_validator: Callable[[str], bool] | None = None,
        request_validator: Callable[[str, str, bool], bool] | None = None,
        storage_state_path: Path | None = None,
        load_third_party_visuals: bool = False,
        channel: str | None = None,
        max_response_bytes: int = 0,
    ) -> None:
        self._channel = channel
        # 0 = off. Otherwise one XHR/fetch reply announced as bigger than this is cancelled: a page that tries to
        # draw hundreds of thousands of rows freezes the browser for minutes and fills the machine's memory.
        self._max_response_bytes = max_response_bytes
        self.config = config or ExecutionConfig()
        self._url_validator = url_validator
        self._request_validator = request_validator
        self._storage_state_path = storage_state_path
        # Let pages show their images, fonts and styles from any host (CDNs differ per site).
        self._load_third_party_visuals = load_third_party_visuals
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._active_frame: Frame | None = None
        self.console_errors: list[str] = []
        self.failed_requests: list[str] = []
        # "<status> <METHOD> <url>" for document/XHR/fetch responses with status >= 400.
        self.http_errors: list[str] = []
        self.dialogs: list[str] = []
        self.oversized: list[str] = []  # "<size> MB <METHOD> <url>" of replies cancelled for being too large
        self._pending: dict[Any, float] = {}  # XHR/fetch still waiting for an answer -> start time
        self._tracing = False

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("BrowserEngine is not started")
        return self._page

    @property
    def active_target(self) -> Page | Frame:
        """Return the active Frame if switched into an iframe, otherwise the active Page."""
        return self._active_frame if self._active_frame is not None else self.page

    def start(self) -> None:
        """Launch browser in an isolated context."""
        if self._pw is not None:
            return
        self._pw = sync_playwright().start()
        launcher = getattr(self._pw, self.config.browser_type, self._pw.chromium)
        self._browser = launcher.launch(headless=self.config.headless, **({"channel": self._channel} if self._channel else {}))
        ctx_kwargs: dict[str, Any] = {
            "service_workers": "block",
            "accept_downloads": False,
            "viewport": {"width": self.config.viewport_width, "height": self.config.viewport_height},
        }
        if self._storage_state_path and self._storage_state_path.exists():
            ctx_kwargs["storage_state"] = str(self._storage_state_path)
        self._context = self._browser.new_context(**ctx_kwargs)
        if self.config.record_trace:
            try:
                self._context.tracing.start(screenshots=True, snapshots=True, sources=False)
                self._tracing = True
            except Exception:  # noqa: BLE001
                self._tracing = False
        if self._request_validator is not None or self._url_validator is not None:
            self._context.route("**/*", self._handle_route)
        self._context.on("page", self._on_new_page)
        self._page = self._context.new_page()
        self._attach_page_listeners(self._page)

    def _attach_page_listeners(self, page: Page) -> None:
        page.on("console", self._on_console)
        page.on("requestfailed", self._on_request_failed)
        page.on("response", self._on_response)
        page.on("dialog", self._on_dialog)
        page.on("request", self._on_request)
        page.on("requestfinished", self._on_request_done)
        page.on("requestfailed", self._on_request_done)

    def _on_request(self, req) -> None:  # type: ignore[no-untyped-def]
        if req.resource_type in ("xhr", "fetch"):
            self._pending[req] = time.monotonic()

    def _on_request_done(self, req) -> None:  # type: ignore[no-untyped-def]
        self._pending.pop(req, None)

    def wait_until_loaded(self, timeout_ms: int = 30000) -> bool:
        """Wait for a screen to finish loading: no data request in flight, no loading indicator and the
        content no longer changing. Single-page apps fetch long after the click, so load events say nothing.
        Returns False if a loading indicator was still showing when we gave up."""
        deadline = time.monotonic() + timeout_ms / 1000
        last, changed_at = None, time.monotonic()
        busy = False
        while True:
            self.page.wait_for_timeout(300)  # also delivers the request events
            now = time.monotonic()
            try:
                busy, size = self.page.evaluate(_LOADING_JS)
            except Exception:  # noqa: BLE001 - mid-navigation
                busy, size = True, None
            if size != last:
                last, changed_at = size, now
            stable = now - changed_at
            waiting = any(now - t < 15 for t in self._pending.values())  # older ones are long-polling
            if not waiting and not busy and stable >= 0.6:
                return True
            if busy and not waiting and stable >= 12:  # an indicator that never goes away
                return False
            if now >= deadline:
                return not busy

    def close_tab(self, tab: Page) -> None:
        """Close an extra tab. Closing one while a request still waits for our allow/block decision
        makes Chromium send it anyway, so stop the tab and answer everything pending first."""
        try:
            tab.evaluate("window.stop()")
            self.page.wait_for_timeout(100)
        except Exception:  # noqa: BLE001 - already closed or mid-navigation
            pass
        tab.close()

    def _on_dialog(self, dialog) -> None:  # type: ignore[no-untyped-def]
        """Record alert/confirm/prompt text as evidence, then dismiss (never auto-accept)."""
        try:
            self.dialogs.append(f"{dialog.type}: {dialog.message[:200]}")
            dialog.dismiss()
        except Exception:  # noqa: BLE001
            pass

    def _on_new_page(self, new_page: Page) -> None:
        self._attach_page_listeners(new_page)

    @staticmethod
    def _is_third_party_visual(req: Any) -> bool:
        """A read-only image/font/stylesheet from another host. Pages, scripts and data requests,
        and anything on the app's own host, still go through the validator."""
        try:
            if req.method != "GET" or req.resource_type not in ("image", "font", "stylesheet"):
                return False
            target = urlsplit(req.url)
            if target.scheme not in ("http", "https") or target.username or target.password:
                return False
            app = urlsplit(req.frame.page.url)
            return bool(app.netloc) and target.netloc != app.netloc
        except Exception:  # noqa: BLE001 - no frame yet: leave it to the validator
            return False

    @staticmethod
    def _is_top_navigation(req: Any) -> bool:
        """Only a top-level navigation can take the browser off the app. Frames (reCAPTCHA, sign-in
        widgets) are judged like other sub-resources, so allowed asset hosts may serve them."""
        if not req.is_navigation_request():
            return False
        try:
            return req.frame.parent_frame is None
        except Exception:  # noqa: BLE001 - popup's first request has no frame yet: it is top-level
            return True

    def _handle_route(self, route) -> None:  # type: ignore[no-untyped-def]
        req = route.request
        try:
            if self._load_third_party_visuals and self._is_third_party_visual(req):
                allowed = True
            elif self._request_validator is not None:
                allowed = self._request_validator(req.url, req.method, self._is_top_navigation(req))
            elif self._url_validator is not None:
                allowed = self._url_validator(req.url)
            else:
                allowed = True
        except Exception:  # noqa: BLE001 - a crashing validator must fail closed, never leave the request hanging
            allowed = False
        try:
            if allowed:
                route.continue_()
            else:
                route.abort()
        except Exception:  # noqa: BLE001 - page/context already closed
            pass

    def _on_console(self, msg) -> None:  # type: ignore[no-untyped-def]
        if msg.type == "error":
            text = msg.text[:300]
            if text.startswith("Failed to load resource"):  # Chromium's text never says which one
                try:
                    where = str((msg.location or {}).get("url", ""))
                except Exception:  # noqa: BLE001
                    where = ""
                if where:
                    text = f"{text} @ {where[:200]}"
            self.console_errors.append(text)

    def _on_request_failed(self, req) -> None:  # type: ignore[no-untyped-def]
        # ERR_ABORTED = the browser cancelled it itself (navigation / SPA route change): not a real failure.
        try:
            reason = str(req.failure or "")
        except Exception:  # noqa: BLE001
            reason = ""
        if "ERR_ABORTED" in reason:
            return
        self.failed_requests.append(f"{req.method} {req.url}")

    def _on_response(self, resp) -> None:  # type: ignore[no-untyped-def]
        try:
            if resp.status >= 400 and resp.request.resource_type in ("document", "xhr", "fetch"):
                self.http_errors.append(f"{resp.status} {resp.request.method} {resp.url}")
            if self._max_response_bytes and resp.request.resource_type in ("xhr", "fetch"):
                size = int(resp.headers.get("content-length") or 0)
                if size > self._max_response_bytes:
                    self.oversized.append(f"{size / 1e6:.1f} MB {resp.request.method} {resp.url}")
                    resp.frame.evaluate("window.stop()")  # aborts the fetch before the page tries to draw it
        except Exception:  # noqa: BLE001
            pass

    def close(self, trace_path: Path | None = None) -> None:
        """Close page, context, browser, and Playwright safely.

        If `trace_path` is given, the Playwright trace (zip) is saved there; otherwise discarded.
        """
        try:
            if self._context is not None:
                if self._tracing:
                    try:
                        if trace_path is not None:
                            trace_path.parent.mkdir(parents=True, exist_ok=True)
                            self._context.tracing.stop(path=str(trace_path))
                        else:
                            self._context.tracing.stop()
                    except Exception:  # noqa: BLE001
                        pass
                    self._tracing = False
                self._context.close()
        finally:
            self._context = None
            self._page = None
            self._active_frame = None
            try:
                if self._browser is not None:
                    self._browser.close()
            finally:
                self._browser = None
                if self._pw is not None:
                    self._pw.stop()
                    self._pw = None

    def list_tabs(self) -> list[dict[str, Any]]:
        if self._context is None:
            return []
        tabs: list[dict[str, Any]] = []
        for idx, p in enumerate(self._context.pages):
            try:
                title = p.title()
            except Exception:  # noqa: BLE001
                title = ""
            tabs.append({"index": idx, "url": p.url, "title": title, "active": p == self._page})
        return tabs

    def focused_element_info(self) -> dict[str, Any] | None:
        """Describe document.activeElement (used to vet keyboard activation such as Enter)."""
        try:
            return self.active_target.evaluate(
                """() => {
                  const el = document.activeElement;
                  if (!el || el === document.body) return null;
                  const form = el.closest('form');
                  let submit = null;
                  if (form) submit = form.querySelector('button[type=submit], input[type=submit], button:not([type])');
                  const txt = (n) => ((n && (n.innerText || n.value)) || '').trim().slice(0, 80);
                  return {
                    tag: el.tagName.toLowerCase(),
                    type: (el.getAttribute('type') || '').toLowerCase(),
                    id: el.id || '',
                    name: el.getAttribute('name') || '',
                    testid: el.getAttribute('data-testid') || '',
                    data_action: el.getAttribute('data-action') || (submit ? (submit.getAttribute('data-action') || '') : ''),
                    href: el.getAttribute('href') || '',
                    text: txt(el),
                    in_form: Boolean(form),
                    form_action: form ? (form.getAttribute('action') || '') : '',
                    submit_label: txt(submit)
                  };
                }"""
            )
        except Exception:  # noqa: BLE001
            return None

    def switch_tab(self, index: int, wait_ms: int = 0) -> str:
        """Activate tab `index`; with `wait_ms` poll for a popup that is still opening (replay)."""
        if self._context is None:
            raise RuntimeError("BrowserEngine is not started")
        waited = 0
        while index >= len(self._context.pages) and waited < wait_ms and self._page is not None:
            self._page.wait_for_timeout(100)
            waited += 100
        pages = self._context.pages
        if index < 0 or index >= len(pages):
            raise ValueError(f"Tab index {index} out of range (0..{len(pages) - 1})")
        self._page = pages[index]
        self._active_frame = None
        self._page.bring_to_front()
        return self._page.url

    def switch_frame(self, target: str) -> str:
        """Switch to an iframe by name, id, or CSS selector, or 'main' to return to top page."""
        cleaned = target.strip()
        if not cleaned or cleaned.lower() in ("main", "top", "default"):
            self._active_frame = None
            return "main"
        for frame in self.page.frames:
            if frame.name == cleaned:
                self._active_frame = frame
                return frame.name or frame.url
        el = self.page.locator(cleaned).first
        if el.count() == 0:
            raise ValueError(f"Frame not found: {target}")
        frame_obj = el.content_frame()
        if frame_obj is None:
            raise ValueError(f"Element '{target}' is not an iframe")
        self._active_frame = frame_obj
        return frame_obj.name or frame_obj.url

    def resolve_unique(self, locator_str: str) -> Locator:
        """Resolve a locator string in the active target and ensure uniqueness."""
        loc = self.active_target.locator(locator_str)
        count = loc.count()
        if count == 0:
            raise ValueError(f"Element not found for locator: {locator_str}")
        if count > 1:
            raise ValueError(f"Ambiguous locator ({count} matches): {locator_str}")
        return loc

    def navigate(self, url: str) -> str:
        self._active_frame = None
        self.page.goto(url, timeout=self.config.navigation_timeout_ms, wait_until="domcontentloaded")
        try:
            self.page.wait_for_load_state("networkidle", timeout=3000)
        except Exception:  # noqa: BLE001
            pass
        return self.page.url

    def back(self) -> str:
        self._active_frame = None
        self.page.go_back(timeout=self.config.navigation_timeout_ms, wait_until="domcontentloaded")
        return self.page.url

    def forward(self) -> str:
        self._active_frame = None
        self.page.go_forward(timeout=self.config.navigation_timeout_ms, wait_until="domcontentloaded")
        return self.page.url

    def refresh(self) -> str:
        self._active_frame = None
        self.page.reload(timeout=self.config.navigation_timeout_ms, wait_until="domcontentloaded")
        return self.page.url

    def _highlight_element(self, loc, label: str = "") -> None:  # type: ignore[no-untyped-def]
        """Show a brief purple outline + touch ripple on the target element in headed mode."""
        if self.config.headless:
            return
        try:
            loc.scroll_into_view_if_needed(timeout=1500)
            loc.evaluate(
                """(el, label) => {
                  try {
                    const prevOutline = el.style.outline;
                    const prevOffset = el.style.outlineOffset;
                    const prevBoxShadow = el.style.boxShadow;
                    el.style.outline = '3px solid #7c3aed';
                    el.style.outlineOffset = '2px';
                    el.style.boxShadow = '0 0 0 6px rgba(124, 58, 237, 0.35)';
                    const rect = el.getBoundingClientRect();
                    const dot = document.createElement('div');
                    dot.setAttribute('data-recordonce-touch', 'true');
                    dot.style.cssText = [
                      'position:fixed',
                      `left:${rect.left + rect.width / 2 - 14}px`,
                      `top:${rect.top + rect.height / 2 - 14}px`,
                      'width:28px',
                      'height:28px',
                      'border-radius:50%',
                      'background:rgba(124,58,237,0.35)',
                      'border:2px solid #a855f7',
                      'pointer-events:none',
                      'z-index:2147483647',
                      'transition:transform 0.45s ease-out, opacity 0.45s ease-out',
                    ].join(';');
                    if (label) {
                      const tag = document.createElement('span');
                      tag.textContent = label;
                      tag.style.cssText = 'position:absolute;left:32px;top:2px;background:#1e1b4b;color:#fff;font:600 11px/1.2 sans-serif;padding:3px 7px;border-radius:6px;white-space:nowrap;box-shadow:0 2px 6px rgba(0,0,0,0.4);';
                      dot.appendChild(tag);
                    }
                    document.body.appendChild(dot);
                    requestAnimationFrame(() => {
                      dot.style.transform = 'scale(1.9)';
                      dot.style.opacity = '0';
                    });
                    setTimeout(() => {
                      try {
                        el.style.outline = prevOutline;
                        el.style.outlineOffset = prevOffset;
                        el.style.boxShadow = prevBoxShadow;
                        dot.remove();
                      } catch (_) {}
                    }, 550);
                  } catch (_) {}
                }""",
                label,
            )
            self.page.wait_for_timeout(180)
        except Exception:  # noqa: BLE001
            pass

    def click(self, locator_str: str) -> None:
        loc = self.resolve_unique(locator_str)
        loc.wait_for(state="visible", timeout=self.config.action_timeout_ms)
        if not loc.is_enabled():
            raise ValueError(f"Element is disabled: {locator_str}")
        self._highlight_element(loc, "Click")
        loc.click(timeout=max(self.config.action_timeout_ms, self.config.navigation_timeout_ms))
        self.page.wait_for_load_state("domcontentloaded", timeout=self.config.navigation_timeout_ms)
        try:
            self.page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:  # noqa: BLE001
            pass

    def fill(self, locator_str: str, value: str) -> None:
        loc = self.resolve_unique(locator_str)
        loc.wait_for(state="visible", timeout=self.config.action_timeout_ms)
        if not loc.is_enabled():
            raise ValueError(f"Element is disabled: {locator_str}")
        self._highlight_element(loc, "Fill")
        loc.fill(value, timeout=self.config.action_timeout_ms)

    def clear_input(self, locator_str: str) -> None:
        self.fill(locator_str, "")

    def select_option(self, locator_str: str, value: str) -> None:
        loc = self.resolve_unique(locator_str)
        loc.wait_for(state="visible", timeout=self.config.action_timeout_ms)
        self._highlight_element(loc, "Select")
        loc.select_option(value, timeout=self.config.action_timeout_ms)

    def check(self, locator_str: str) -> None:
        loc = self.resolve_unique(locator_str)
        self._highlight_element(loc, "Check")
        loc.check(timeout=self.config.action_timeout_ms)

    def uncheck(self, locator_str: str) -> None:
        loc = self.resolve_unique(locator_str)
        self._highlight_element(loc, "Uncheck")
        loc.uncheck(timeout=self.config.action_timeout_ms)

    def press_key(self, key: str) -> None:
        self.page.keyboard.press(key)

    def scroll(self, direction: str = "down", amount: int = 400) -> None:
        delta = amount if direction == "down" else -amount
        self.page.mouse.wheel(0, delta)

    def hover(self, locator_str: str) -> None:
        loc = self.resolve_unique(locator_str)
        self._highlight_element(loc, "Hover")
        loc.hover(timeout=self.config.action_timeout_ms)

    def double_click(self, locator_str: str) -> None:
        loc = self.resolve_unique(locator_str)
        loc.wait_for(state="visible", timeout=self.config.action_timeout_ms)
        self._highlight_element(loc, "Double Click")
        loc.dblclick(timeout=self.config.action_timeout_ms)

    def right_click(self, locator_str: str) -> None:
        loc = self.resolve_unique(locator_str)
        loc.wait_for(state="visible", timeout=self.config.action_timeout_ms)
        self._highlight_element(loc, "Right Click")
        loc.click(button="right", timeout=self.config.action_timeout_ms)

    def wait_for_url(self, pattern: str, timeout_ms: int | None = None) -> None:
        self.page.wait_for_url(f"**{pattern}**" if "*" not in pattern else pattern, timeout=timeout_ms or self.config.navigation_timeout_ms)

    def read_text(self, locator_str: str) -> str:
        loc = self.resolve_unique(locator_str)
        return loc.inner_text(timeout=self.config.action_timeout_ms)

    def read_table(self, locator_str: str) -> dict[str, Any]:
        """Extract headers and rows from a visible HTML table."""
        loc = self.resolve_unique(locator_str)
        loc.wait_for(state="visible", timeout=self.config.action_timeout_ms)
        return loc.evaluate(
            """(table) => {
              const headers = Array.from(table.querySelectorAll('thead th, tr:first-child th')).map(th => th.innerText.trim());
              const rows = Array.from(table.querySelectorAll('tbody tr, tr')).map(tr =>
                Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim())
              ).filter(r => r.length > 0);
              return { headers, rows };
            }"""
        )

    def wait_for_element(self, locator_str: str, timeout_ms: int | None = None) -> None:
        loc = self.active_target.locator(locator_str).first
        loc.wait_for(state="visible", timeout=timeout_ms or self.config.action_timeout_ms)

    def wait_for_text(self, text: str, timeout_ms: int | None = None) -> None:
        self.active_target.get_by_text(text).first.wait_for(
            state="visible", timeout=timeout_ms or self.config.action_timeout_ms
        )

    def screenshot(self, path: Path) -> str:
        """Capture a screenshot; returns "" (never raises) if the page is gone/crashed."""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(path), full_page=False)
            return str(path)
        except Exception:  # noqa: BLE001
            return ""
