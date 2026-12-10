"""State-based SPA (URL never changes): sub-tabs behind a replaced view, new-tab links, row menus, blocked CDNs."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from config.settings import AppSettings
from core.agent.interaction_tester import row_label
from core.agent.menu_crawler import AuthenticatedMenuExplorer
from core.browser.engine import BrowserEngine
from core.models import ExecutionStatus
from core.safety.policy import SafetyPolicyEngine

PAGE = """<!doctype html><html><body>
<header><a href="/store" target="_blank">View Store</a></header>
<nav><button onclick="show('home')">Home</button><button onclick="show('master')">Master Data</button><button onclick="menu()">&#128230; Low stock</button><button onclick="office()">Manage Office</button></nav>
<main></main>
<script>
const views = {
  home: '<h1>Home</h1><img src="http://localhost:PORT/pic.png"><button role="switch">Show prices</button>'
      + '<button onclick="menu()">More for Anna</button> <button onclick="menu()">More for Ben</button>',
  master: '<h1>Master Data</h1><div role="tablist"><button role="tab" onclick="sub(1)">Sizes</button>'
      + '<button role="tab" onclick="sub(2)">Statuses</button></div>'
      + '<button onclick="editor()">+ Create category</button><p id="body">Pick a preset</p>'
};
function show(v) { document.querySelector('main').innerHTML = views[v]; }
function sub(n) { document.getElementById('body').textContent = 'Preset list ' + n; }
function editor() { document.querySelector('main').innerHTML = '<h1>New category</h1><input name="c">'; }
function menu() { const p = document.createElement('p'); p.textContent = 'row actions';
  document.querySelector('main').appendChild(p); }
function office() {
  document.querySelector('main').innerHTML = '<div role="progressbar">...</div>';
  fetch('/slow').then(() => { document.querySelector('main').innerHTML =
    '<h1>Officers</h1><table><tr><td>A</td></tr></table>'; });
}
show('home');
fetch('http://localhost:PORT/data').catch(() => {});
</script></body></html>"""


_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    hits: list[str] = []

    def do_GET(self):  # noqa: N802
        self.hits.append(self.path)
        if self.path == "/slow":
            time.sleep(4)
        data, kind = PAGE.replace("PORT", str(self.server.server_address[1])).encode(), "text/html"
        if self.path == "/pic.png":  # a real image: browsers refuse a page served as one from another host
            data, kind = _PNG, "image/png"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def spa_url():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/admin"
    finally:
        srv.shutdown()
        srv.server_close()


def test_subtabs_survive_a_replaced_view_and_artifacts_are_not_failures(spa_url: str) -> None:
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [spa_url.split("//", 1)[1].split("/", 1)[0]]
    rep = AuthenticatedMenuExplorer(s).run(url=spa_url, interact=True)

    results = {g.description: g for g in rep.goals}
    assert rep.status == ExecutionStatus.PASS, [(d, g.actual_result) for d, g in results.items()]
    assert "Open menu/tab 'Sizes'" in results and "Open menu/tab 'Statuses'" in results
    assert "new browser tab" in results["Open menu/tab 'View Store'"].actual_result
    office = results["Open menu/tab 'Manage Office'"].actual_result
    assert "Officers (1 tables" in office and "to load" in office  # waited for the slow screen
    assert not any("Show prices" in d for d in results)  # switches are never flipped
    assert sum("More for" in d for d in results) == 1  # one row menu, not one per row
    assert "localhost" in rep.summary and "Allowed Asset Hosts" in rep.summary
    assert "/pic.png" in _H.hits  # a third-party image is shown ...
    assert "/data" not in _H.hits  # ... but data requests to unlisted hosts stay blocked
    assert not any("pic.png" in r or "/data" in r for r in rep.failed_requests)


def test_cli_prints_emoji_labels_when_output_is_piped_as_cp1252(spa_url: str) -> None:
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    proc = subprocess.run(
        [sys.executable, "cli.py", "explore", "--url", spa_url], capture_output=True, env=env, timeout=180
    )
    out = proc.stdout.decode("utf-8", "replace")
    assert proc.returncode == 0, out + proc.stderr.decode("utf-8", "replace")
    assert "\U0001f4e6 Low stock" in out


def test_frames_may_come_from_asset_hosts_but_pages_may_not(spa_url: str) -> None:
    port = spa_url.split(":")[2].split("/")[0]
    s = AppSettings()
    s.execution.headless = True
    safety = SafetyPolicyEngine(s.execution.model_copy(update={
        "allowed_hosts": [f"127.0.0.1:{port}"], "allowed_asset_hosts": ["localhost"]}))
    browser = BrowserEngine(
        config=s.execution,
        request_validator=lambda u, m, nav: safety.validate_network_request(u, m, nav).allowed,
    )
    browser.start()
    try:
        browser.navigate(spa_url)
        browser.page.evaluate(
            "u => new Promise(r => { const f = document.createElement('iframe'); f.onload = r; f.src = u;"
            " document.body.appendChild(f); })", f"http://localhost:{port}/frame")
        assert browser.page.frames[1].locator("nav").count() == 1
        with pytest.raises(Exception):
            browser.page.goto(f"http://localhost:{port}/page")
    finally:
        browser.close()


def test_closing_a_tab_never_releases_a_blocked_request(spa_url: str) -> None:
    """The tab's request arrives while the driver is busy, then the tab is closed."""
    s = AppSettings()
    s.execution.headless = True
    browser = BrowserEngine(config=s.execution, request_validator=lambda u, m, nav: "/data" not in u)
    browser.start()
    _H.hits.clear()
    try:
        browser.navigate(spa_url)
        for delay in (0, 20, 50, 100) * 4:
            with browser.page.expect_popup() as info:
                browser.page.evaluate("u => window.open(u)", spa_url.replace("/admin", "/tab"))
            tab = info.value
            tab.wait_for_load_state()
            tab.evaluate("d => { setTimeout(() => fetch('/data').catch(() => {}), d); }", delay)
            time.sleep(0.15)
            browser.close_tab(tab)
            browser.page.wait_for_timeout(100)
    finally:
        browser.close()
    assert "/data" not in _H.hits


def test_row_label_groups_per_row_buttons() -> None:
    assert row_label("More for Anna") == row_label("More for Ben") == "More"
    assert row_label("View Details") == "View Details"
