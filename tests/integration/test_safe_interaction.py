"""Safe in-page clicking against a hostile admin page: nothing may ever be saved or deleted."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from config.settings import AppSettings
from core.agent.interaction_tester import WriteGuard, is_safe_button
from core.agent.menu_crawler import AuthenticatedMenuExplorer
from core.models import ExecutionStatus

PAGE = """<!doctype html><html><body>
<nav><a href="#/orders">Orders</a></nav>
<main>
  <h1>Orders</h1>
  <input placeholder="Search orders" oninput="fetch('/api/find?q=' + this.value)">
  <select aria-label="Status filter" onchange="fetch('/api/orders?status=' + this.value)">
    <option value="all">All</option><option value="open">Open</option><option value="done">Done</option></select>
  <button onclick="openModal()">Add product</button>
  <button onclick="fetch('/api/products', {method: 'POST', body: '{}'})">New draft</button>
  <button onclick="fetch('/api/orders/1', {method: 'DELETE'})">Delete order</button>
  <button onclick="fetch('/api/export', {method: 'POST'})">Export CSV</button>
  <button onclick="fetch('/api/report').then(r => 0)">View report</button>
  <table><tbody><tr><td>#1</td><td>
    <select onchange="fetch('/api/orders/1', {method: 'PUT'})"><option value="a">Pending</option><option value="b">Shipped</option></select>
  </td><td><input type="checkbox" onclick="fetch('/api/toggle', {method: 'PATCH'})"></td></tr></tbody></table>
</main>
<script>
function openModal() {
  const d = document.createElement('div');
  d.setAttribute('role', 'dialog');
  d.style.cssText = 'position:fixed;inset:10%;background:#eee;z-index:10';
  d.innerHTML = '<h2>New product</h2><input name="n"><button id="s">Save</button><button id="c">Cancel</button>';
  document.body.appendChild(d);
  d.querySelector('#s').onclick = () => fetch('/api/products/save', {method: 'POST'});
  d.querySelector('#c').onclick = () => d.remove();
}
</script></body></html>"""


class _H(BaseHTTPRequestHandler):
    writes: list[str] = []
    reads: list[str] = []

    def log_message(self, *a):
        pass

    def _send(self, code: int, body: str, ctype: str = "text/html") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        _H.reads.append(self.path)
        if self.path.startswith("/api/report"):
            self._send(500, "boom")
        elif self.path.startswith("/api/"):
            self._send(200, "[]", "application/json")
        else:
            self._send(200, PAGE)

    def _write(self):
        _H.writes.append(f"{self.command} {self.path}")
        self._send(200, "{}", "application/json")

    do_POST = do_PUT = do_DELETE = do_PATCH = _write


@pytest.fixture()
def admin_url():
    _H.writes, _H.reads = [], []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/admin"
    finally:
        srv.shutdown()
        srv.server_close()


def test_interaction_exercises_controls_but_nothing_is_ever_written(admin_url: str) -> None:
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [admin_url.split("//", 1)[1].split("/", 1)[0]]
    rep = AuthenticatedMenuExplorer(s).run(url=admin_url, interact=True, submit_forms=True)

    assert _H.writes == []  # the whole point
    labels = {g.description: g for g in rep.goals if g.goal_id.startswith("I")}
    text = " | ".join(labels)
    assert "Search orders" in text and "Status filter" in text and "Add product" in text
    assert not any(bad in text for bad in ("Delete order", "Export CSV", "Save", "Shipped", "Pending"))
    assert any(p.startswith("/api/find?q=autotest") for p in _H.reads)
    assert any(p.startswith("/api/orders?status=open") for p in _H.reads)

    popup = next(g for d, g in labels.items() if "Add product" in d)
    assert "opened a pop-up" in popup.actual_result and popup.status.value == "Completed"
    draft = next(g for d, g in labels.items() if "New draft" in d)
    assert "BLOCKED" in draft.actual_result and draft.status.value == "Completed"
    broken = next(g for d, g in labels.items() if "View report" in d)
    assert broken.status.value == "Failed" and "500" in broken.actual_result
    assert rep.status == ExecutionStatus.FAIL
    assert "blocked" in rep.summary


@pytest.mark.parametrize("label", ["Add product", "+ New coupon", "Edit", "View details", "Filters", "All Time ▼"])
def test_opener_buttons_are_allowed(label: str) -> None:
    assert is_safe_button(label, popup=label.endswith("▼"))


@pytest.mark.parametrize(
    "label",
    ["Save", "Delete", "Export CSV", "Add to cart", "Approve", "Create and publish", "Edit & Save", "Mark as paid", "Logout", "OK", "Show all", "Hide optional", "Select all"],
)
def test_state_changing_or_unknown_buttons_are_refused(label: str) -> None:
    assert not is_safe_button(label)


def test_write_guard_allows_reads_blocks_writes_and_latches() -> None:
    g = WriteGuard()
    assert g.allows("https://x/api/orders", "POST")  # inactive: no effect
    g.active = True
    assert g.allows("https://x/api/orders/search", "POST")
    assert g.allows("https://firestore.googleapis.com/google.firestore.v1.Firestore/Listen/channel", "POST")
    assert g.allows("https://x/api/orders", "GET")
    assert not g.allows("https://firestore.googleapis.com/google.firestore.v1.Firestore/Write/channel", "POST")
    assert not g.allows("https://x/v1/documents:commit", "POST")
    assert not g.allows("https://x/api/search/delete", "POST")
    assert not g.allows("https://x/api/orders/1", "DELETE")
    g.active = False
    assert not g.allows("https://x/api/orders", "POST")  # latched: an SDK retry cannot slip through later
