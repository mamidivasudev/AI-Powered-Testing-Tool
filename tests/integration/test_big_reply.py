"""A Search that makes the server send a huge reply must not freeze Auto Explore."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from config.settings import AppSettings
from core.agent.menu_crawler import AuthenticatedMenuExplorer

PAGE = """<!doctype html><html><body>
<nav><a href="#" id="data">Data</a></nav><main></main>
<script>
document.getElementById('data').onclick = (e) => { e.preventDefault();
  document.querySelector('main').innerHTML = '<h1>Audit</h1><button id="go">SEARCH</button><div id="out">nothing yet</div>';
  document.getElementById('go').onclick = async () => {
    try {
      const rows = await (await fetch('/big')).json();
      fetch('/rendered');  // only reached when the whole reply was received and parsed
      document.getElementById('out').textContent = rows.length + ' rows';
    } catch (err) { document.getElementById('out').textContent = 'failed to load'; }
  };
};
</script></body></html>"""

BIG = b"[" + b'{"a":1},' * 1_500_000 + b"{}]"  # about 12 MB


class _H(BaseHTTPRequestHandler):
    seen: list[str] = []

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        _H.seen.append(self.path)
        data, kind = (BIG, "application/json") if self.path == "/big" else (PAGE.encode(), "text/html")
        if self.path == "/rendered":
            data, kind = b"{}", "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:  # the browser cancelled the download: that is the point
            pass


@pytest.fixture()
def app_url():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/dashboard"
    finally:
        srv.shutdown()
        srv.server_close()


def test_huge_reply_is_cancelled_and_reported(app_url: str) -> None:
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.max_response_mb = 5  # the test reply is about 12 MB
    s.execution.allowed_hosts = [app_url.split("//", 1)[1].split("/", 1)[0]]
    _H.seen.clear()
    t0 = time.monotonic()
    rep = AuthenticatedMenuExplorer(s).run(url=app_url, interact=True)

    search = [g for g in rep.goals if "SEARCH" in g.description]
    assert search, [(g.description, g.actual_result) for g in rep.goals]
    assert "Very large reply" in search[0].actual_result and "no paging" in search[0].actual_result
    assert "/rendered" not in _H.seen  # the page never got to draw the rows
    assert time.monotonic() - t0 < 120


def test_a_large_but_normal_reply_still_loads(app_url: str) -> None:
    s = AppSettings()  # default limit: a 12 MB list (like an officers dropdown) is legitimate
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [app_url.split("//", 1)[1].split("/", 1)[0]]
    _H.seen.clear()
    rep = AuthenticatedMenuExplorer(s).run(url=app_url, interact=True)

    assert "/rendered" in _H.seen
    assert not any("Very large reply" in g.actual_result for g in rep.goals)
