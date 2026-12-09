"""Manual recording follows popups / new tabs, and replay's switch_tab waits for a slow popup."""

from __future__ import annotations

import pytest

from config.settings import AppSettings
from core.browser.engine import BrowserEngine
from core.recording.manual_recorder import ManualRecorder
from demo_application.server import HMSDemoServer


@pytest.fixture()
def hms_url():
    server = HMSDemoServer()
    base = server.start()
    try:
        yield base
    finally:
        server.stop()


def _settings(base: str) -> AppSettings:
    s = AppSettings()
    s.execution.headless = True
    port = base.rsplit(":", 1)[-1].split("/", 1)[0]
    s.execution.allowed_hosts = [f"127.0.0.1:{port}", f"localhost:{port}"]
    return s


def test_recorder_emits_switch_tab_when_user_moves_between_tabs(hms_url: str) -> None:
    rec = ManualRecorder(settings=_settings(hms_url))
    rec.start(f"{hms_url}/login")
    try:
        page0 = rec.browser.page
        page0.evaluate(
            "() => { const a = document.createElement('a'); a.id='pop'; a.target='_blank';"
            " a.href='/login'; a.textContent='Pop'; document.body.appendChild(a); }"
        )
        page0.locator("#username").fill("first")
        rec.poll(300)
        page0.locator("#pop").click()
        rec.poll(1500)
        pages = rec.browser._context.pages
        assert len(pages) == 2
        pages[1].locator("#username").fill("second")
        rec.poll(400)
        page0.locator("#username").fill("third")  # back on the original tab
        rec.poll(400)
        actions = [(s.action, s.value) for s in rec.builder._steps]
    finally:
        recording = rec.stop()
    assert ("switch_tab", "1") in actions
    assert actions[-2:] == [("switch_tab", "0"), ("fill", "third")]
    assert recording.steps[-1].action == "fill"


def test_switch_tab_waits_for_popup_that_opens_late(hms_url: str) -> None:
    settings = _settings(hms_url)
    browser = BrowserEngine(config=settings.execution)
    browser.start()
    try:
        browser.navigate(f"{hms_url}/login")
        browser.page.evaluate("() => setTimeout(() => window.open('/login'), 400)")
        with pytest.raises(ValueError):
            browser.switch_tab(1)  # no waiting: popup not there yet
        url = browser.switch_tab(1, wait_ms=5000)
        assert url.endswith("/login")
    finally:
        browser.close()
