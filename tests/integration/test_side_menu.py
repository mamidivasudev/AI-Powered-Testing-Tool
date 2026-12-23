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
    requests: list[str] = []

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        _H.requests.append(self.path)
        data = (REPORTS_PAGE if self.path.startswith("/reports") else PAGE).encode()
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


REPORTS_PAGE = """<!doctype html><html><head><style>
.c { cursor: pointer; padding: 6px; } .list { position: absolute; left: 0; top: 40px; width: 180px; }
main { margin-left: 220px; } .dd { display: inline-block; border: 1px solid #999; min-width: 120px; cursor: pointer; }
</style></head><body>
<div class="list" id="list"></div><main></main>
<ul role="listbox" id="names" style="display:none;margin-left:220px"></ul>
<ul role="listbox" id="opts" style="display:none;margin-left:220px"></ul>
<script>
fetch('/loaded');
const $ = (s) => document.querySelector(s);
function show(name) {
  $('main').innerHTML = '<h1>' + name + '</h1><label id="l">District</label> '
    + '<div class="dd" role="button" aria-haspopup="listbox" aria-labelledby="l v" id="v">&#8203;</div> '
    + '<div><label>Officer</label><div role="combobox"><input id="combo" autocomplete="off"></div></div>'
    + '<div><label>Post</label><div role="combobox"><input id="combo" autocomplete="off"></div></div>'
    + '<label><input type="checkbox" id="sub"> Include subordinates</label>'
    + '<div class="form-switch"><input type="checkbox" id="sw"> Live mode</div>'
    + '<button type="button" id="go">SEARCH</button><p id="res">No data found</p>'
    + '<table><tbody><tr><td><input type="checkbox" id="row"></td></tr></tbody></table>';
  document.querySelectorAll('input[type=checkbox]').forEach((c) => { c.onchange = () => fetch('/box/' + c.id + '/' + c.checked); });
  document.querySelectorAll('input').forEach((i) => { i.onclick = () => {
    const ul = $('#names'); ul.innerHTML = ''; ul.style.display = 'block';
    const li = document.createElement('li'); li.setAttribute('role', 'option');
    li.textContent = i.closest('[role=combobox]').previousElementSibling.textContent + ' one';
    li.onclick = () => { i.value = li.textContent; ul.style.display = 'none'; }; ul.appendChild(li); }; });
  $('#v').onclick = () => { $('#opts').style.display = 'block'; };
  $('#go').onclick = () => { $('#res').textContent = 'Result for ' + name + ' ' + $('#v').textContent; };
}
['East', 'West'].forEach((n) => { const li = document.createElement('li'); li.setAttribute('role', 'option');
  li.textContent = n; li.onclick = () => { $('#v').textContent = n; $('#opts').style.display = 'none'; };
  $('#opts').appendChild(li); });
['Summary Reports', 'Yearly Report', 'Duplicate Posts', 'Approve'].forEach((n) => {
  const d = document.createElement('div'); d.className = 'c'; d.textContent = n; d.onclick = () => show(n);
  $('#list').appendChild(d); });
show('Summary Reports');
</script></body></html>"""


def test_left_side_list_and_custom_dropdowns_are_checked_on_every_screen(app_url: str) -> None:
    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [app_url.split("//", 1)[1].split("/", 1)[0]]
    url = app_url.replace("/dashboard", "/reports")
    _H.requests.clear()
    rep = AuthenticatedMenuExplorer(s).run(url=url, interact=True)
    assert _H.requests.count("/loaded") == 1, _H.requests  # Search and dropdowns never reload the app

    names = [g.description for g in rep.goals]
    for screen in ("Summary Reports", "Yearly Report", "Duplicate Posts"):
        assert f"Open menu/tab '{screen}'" in names, (screen, names)
    assert not any("Approve" in n for n in names)
    picked = [g for g in rep.goals if "District" in g.description and "picked" in g.actual_result]
    searched = [g for g in rep.goals if "SEARCH" in g.description]
    assert len(picked) >= 3 and len(searched) >= 3, [(g.description, g.actual_result) for g in rep.goals]
    # The filter checkbox is ticked and put back; the switch and the table-row checkbox are left alone.
    boxes = [p for p in _H.requests if p.startswith("/box/")]
    assert set(boxes) == {"/box/sub/true", "/box/sub/false"}, boxes
    assert boxes.count("/box/sub/true") == boxes.count("/box/sub/false") >= 3, boxes
    assert any("Include subordinates" in g.description and "pressed Search" in g.actual_result for g in rep.goals)
    # Both type-to-search dropdowns, although the page gives their inputs the same id.
    for field in ("Officer", "Post"):
        hits = [g for g in rep.goals if f"/ {field}'" in g.description and f"picked '{field} one'" in g.actual_result]
        assert len(hits) >= 3, (field, [(g.description, g.actual_result) for g in rep.goals])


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


def test_manual_covers_a_side_list_and_describes_dropdowns(app_url: str) -> None:
    from services.user_manual import Manual

    s = AppSettings()
    s.execution.headless = True
    s.execution.replay_step_delay_sec = 0.0
    s.execution.allowed_hosts = [app_url.split("//", 1)[1].split("/", 1)[0]]
    scan = Manual(app_url.replace("/dashboard", "/reports"), channel=None, limit=20, images=False)
    pages = scan.scan(s)

    titles = [p.title for p in pages]
    assert any(t.startswith("Duplicate Posts") for t in titles), titles  # a page name that contains "duplicate"
    assert not any("Approve" in t for t in titles)  # a lone command word is not a page
    text = "\n".join(p.text for p in pages)
    assert "What you can do" in text and "choose a value in" in text and "Officer" in text
    assert "SEARCH — Click to show the matching results" in text


def test_a_long_list_is_data_not_a_menu(tmp_path):
    from core.agent import menu_discovery
    assert menu_discovery._MAX_SIDE_LIST == 30


def test_a_covered_menu_item_gets_no_frame(app_url: str) -> None:
    from playwright.sync_api import sync_playwright
    from services.user_manual import HILITE
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 600, "height": 400})
        page.set_content(
            "<button id=a style='position:absolute;left:20px;top:20px'>Orders</button>"
            "<button id=b style='position:absolute;left:200px;top:20px'>Reports</button>"
            "<div style='position:fixed;left:0;top:0;width:150px;height:100px;background:#fff'></div>")
        found = page.evaluate(HILITE, ["Orders", "Reports"])
        b.close()
    assert len(found) == 1 and found[0][0] > 150  # only Reports: Orders is under the white layer
