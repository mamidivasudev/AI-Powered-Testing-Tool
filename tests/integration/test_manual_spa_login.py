"""The User Manual scan must work on a script-driven (SPA) login and still never let the app write."""

from __future__ import annotations

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from config.settings import AppSettings
from services.user_manual import Manual

LOGIN_PAGE = """<!doctype html><html><body><div id="app">
<form id="f"><input name="user" type="text" placeholder="Phone"><input type="password" placeholder="Password">
<button type="submit">LOGIN</button></form></div>
<script>
const app = document.getElementById('app');
function show(name) {
  app.innerHTML = '<nav><a href="#/home">Home</a> <a href="#/orders">Orders</a> <a href="#/staff">Staff</a></nav><h1>' + name
    + '</h1><button>Refresh</button>';
  fetch('/api/write', {method: 'POST', body: '{}'}).catch(() => {});   // an app that writes on every screen
}
document.getElementById('f').onsubmit = async (e) => {
  e.preventDefault();
  const r = await fetch('/api/login', {method: 'POST', body: '{}'});
  if (r.ok) { show('Home'); window.onhashchange = () => show(location.hash.slice(2)); }
};
</script></body></html>"""

GET_FORM_PAGE = """<!doctype html><html><body><form method="get" action="/login">
<input name="user"><input type="password" name="pw"><button type="submit">Login</button></form></body></html>"""


class _H(BaseHTTPRequestHandler):
    posts: list[str] = []

    def log_message(self, *a):
        pass

    def _send(self, data: bytes, kind: str = "text/html") -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._send((GET_FORM_PAGE if self.path.startswith("/getform") else LOGIN_PAGE).encode())

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        _H.posts.append(self.path)
        self._send(b"{}", "application/json")


@pytest.fixture()
def base_url():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _settings(base: str) -> AppSettings:
    s = AppSettings()
    s.execution.headless = True
    s.execution.allowed_hosts = [urlsplit(base).netloc]
    return s


def test_spa_login_works_and_writes_stay_blocked(base_url: str) -> None:
    _H.posts.clear()
    scan = Manual(base_url + "/login", channel=None, limit=10)
    pages = scan.scan(_settings(base_url), "9999999999", "secret-pass")
    titles = {p.title for p in pages}
    assert {"Sign in", "Home"} <= titles and any("Orders" in t for t in titles), (titles, scan.notes)
    assert _H.posts == ["/api/login"], _H.posts  # the sign-in went through; the app's own writes did not
    assert all("secret-pass" not in p.text for p in pages)


def test_a_login_form_that_uses_get_is_still_refused(base_url: str) -> None:
    scan = Manual(base_url + "/getform", channel=None, limit=5)
    assert scan.scan(_settings(base_url), "u", "p") == []
    assert any("Refusing GET login" in n for n in scan.notes), scan.notes  # and the reason is shown


def test_scan_page_asks_before_allowing_a_new_host(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from ui.screens.user_manual import ManualScreen

    _app = QApplication.instance() or QApplication([])
    screen = ManualScreen(AppSettings())
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.pop(0))
    url = "https://app.example.test/#/Login"
    assert screen.allow_host("http://127.0.0.1:8000/login") is True  # already allowed: no question
    assert screen.allow_host(url) is False and "app.example.test" not in screen.settings.execution.allowed_hosts
    assert screen.allow_host(url) is True and "app.example.test" in screen.settings.execution.allowed_hosts
