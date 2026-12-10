"""Auto-login on single-page apps: sign-in finishes over XHR, seconds after the click, without navigating."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from config.settings import AppSettings
from core.agent.menu_crawler import AuthenticatedMenuExplorer
from core.models import ExecutionStatus

PAGE = """<!doctype html><html><body>
<div id="app">
  <p>Forgot it? A wrong password locks nothing.</p>
  <input type="text" name="user"><input type="password" name="pw">
  <button type="submit" onclick="login()">Login</button><p id="msg"></p>
</div>
<script>
function login() {
  const ok = document.querySelector('[name=pw]').value === 'right';
  setTimeout(() => {
    if (!ok) { document.getElementById('msg').textContent = 'Invalid credentials'; return; }
    document.getElementById('app').innerHTML = '<h1>Admin</h1><nav><a href="#/orders">Orders</a></nav><p>Dashboard ready</p>';
  }, 3500);
}
</script></body></html>"""


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        data = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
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


def _explore(url: str, password: str):
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [url.split("//", 1)[1].split("/", 1)[0]]
    return AuthenticatedMenuExplorer(s).run(url=url, username="admin", password=password)


def test_slow_spa_login_is_not_reported_as_failed(spa_url: str) -> None:
    rep = _explore(spa_url, "right")
    assert rep.status == ExecutionStatus.PASS, rep.summary
    assert any("Orders" in g.description for g in rep.goals)


def test_wrong_password_on_spa_fails_as_soon_as_the_error_appears(spa_url: str) -> None:
    started = time.monotonic()
    rep = _explore(spa_url, "nope")
    assert rep.status == ExecutionStatus.FAIL
    assert "invalid username or password" in rep.summary
    assert time.monotonic() - started < 15  # did not sit out the whole timeout
