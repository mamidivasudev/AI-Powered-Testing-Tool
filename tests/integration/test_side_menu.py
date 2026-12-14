"""Side menu behind an icon button, <div> groups and a row of module tiles (no links, no <nav>)."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from config.settings import AppSettings
from core.agent.menu_crawler import AuthenticatedMenuExplorer

PAGE = """<!doctype html><html><head><style>
.c { cursor: pointer; padding: 4px; } .row { display: flex; gap: 8px; }
#panel { position: fixed; top: 0; left: 0; width: 220px; height: 100%; background: #eee; display: none; }
</style></head><body>
<div class="row"><div class="c" id="burger"><svg width="24" height="24"></svg></div><b>Road Assets</b></div>
<div class="row" id="tiles"></div>
<nav><a href="#" id="cards">Cards</a> <a href="#" id="rep">Reports</a></nav>
<main></main>
<div id="panel"></div>
<div id="pop" role="dialog" style="display:none;position:fixed;inset:0;background:#fff">
<button aria-label="Close" id="hidden_x">x</button>
<div style="position:absolute;top:0;left:0;width:100%;height:60px;background:#ddd">
<button aria-label="Close" id="real_x">Close</button></div></div>
<script>
const $ = (s) => document.querySelector(s);
function open_(title, body) { $('main').innerHTML = '<h1>' + title + '</h1>' + (body || '<table><tr><td>x</td></tr></table>');
  history.pushState({}, '', '/' + title.replace(/ /g, '-')); }
function item(parent, label, fn) { const d = document.createElement('div'); d.className = 'c'; d.textContent = label;
  d.onclick = (e) => { e.stopPropagation(); fn(d); }; parent.appendChild(d); return d; }
function group(name, children) {
  const box = document.createElement('div'); $('#panel').appendChild(box);
  const sub = document.createElement('div'); sub.style.display = 'none';
  item(box, name, () => { sub.style.display = sub.style.display === 'none' ? 'block' : 'none'; });
  box.appendChild(sub);
  children.forEach(([label, body]) => item(sub, label, () => { $('#panel').style.display = 'none'; open_(label, body); }));
}
group('Manage', [['Users'], ['Roles']]);
group('Navigation', [['Quick Access', '<p>No Data Found</p>'], ['Video List']]);
item($('#panel'), 'Logout', () => open_('LOGGED OUT'));
['PIS', 'NM', 'RIS', 'BMS', 'Delete'].forEach((n) => item($('#tiles'), n, () => open_(n + ' module')));
$('#cards').onclick = (e) => { e.preventDefault(); $('#pop').style.display = 'block'; };
$('#real_x').onclick = () => { $('#pop').style.display = 'none'; };
$('#rep').onclick = (e) => { e.preventDefault(); open_('Reports'); };
$('#burger').onclick = () => { $('#panel').style.display = $('#panel').style.display === 'block' ? 'none' : 'block'; };
addEventListener('keydown', (e) => { if (e.key === 'Escape') $('#panel').style.display = 'none'; });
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
def app_url():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/dashboard"
    finally:
        srv.shutdown()
        srv.server_close()


def test_side_menu_groups_and_tiles_are_all_visited(app_url: str) -> None:
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [app_url.split("//", 1)[1].split("/", 1)[0]]
    rep = AuthenticatedMenuExplorer(s).run(url=app_url)

    results = {g.description.split("'")[1]: g.actual_result for g in rep.goals}
    for name in ("PIS", "NM", "RIS", "BMS", "Manage", "Users", "Roles", "Navigation", "Quick Access", "Video List"):
        assert name in results, (name, results, rep.summary)
    assert "Users (1 tables" in results["Users"] and "Video List (1 tables" in results["Video List"]
    assert "No Data Found" in results["Quick Access"] and "Quick Access" in rep.summary
    assert "menu group with 2 item(s)" in results["Manage"]
    assert "Delete" not in results and "Logout" not in results
    # "Cards" leaves a full-screen pop-up that ignores Escape: it must be closed before the next menu.
    assert "Reports (1 tables" in results["Reports"] and "Close" not in results
