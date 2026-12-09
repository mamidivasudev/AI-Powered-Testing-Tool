"""FormTester: pure helpers plus browser behaviour against a tiny local app (500s, read-only, destructive forms)."""

from __future__ import annotations

import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from config.settings import ExecutionConfig
from core.agent.form_tester import FormTester, invalid_value, sample_value, skip_reason
from core.browser.engine import BrowserEngine
from core.safety.policy import SafetyPolicyEngine

ERR = re.compile(r"internal server error", re.I)


# ------------------------------------------------------------------ pure helpers
def _f(**kw):
    base = {"type": "text", "name": "", "label": "", "required": False, "disabled": False, "readonly": False,
            "min": "", "max": "", "maxlength": 0, "options": []}
    base.update(kw)
    return base


def test_sample_values_by_type_and_hint() -> None:
    assert sample_value(_f(type="email")) == "qa.autotest@example.com"
    assert sample_value(_f(type="text", name="user_email")) == "qa.autotest@example.com"
    assert sample_value(_f(type="number", name="age")) == "30"
    assert sample_value(_f(type="number", min="5")) == "5"
    assert sample_value(_f(type="text", name="mobile")) == "9876543210"
    assert sample_value(_f(type="text", name="full_name")) == "QA AutoTest"
    assert sample_value(_f(type="text", maxlength=4)) == "Auto"
    assert sample_value(_f(type="select", options=[{"value": "", "disabled": False}, {"value": "x", "disabled": True},
                                                   {"value": "y", "disabled": False}])) == "y"
    assert sample_value(_f(type="checkbox", name="consent")) is True
    assert sample_value(_f(type="checkbox", name="newsletter")) is False
    assert sample_value(_f(type="password")) is None
    assert sample_value(_f(type="text", disabled=True)) is None


def test_invalid_values_only_for_html5_checkable_types() -> None:
    assert invalid_value(_f(type="email")) == "not-an-email"
    assert invalid_value(_f(type="url")) == "not a url"
    assert invalid_value(_f(type="number", max="10")) == "11"
    assert invalid_value(_f(type="number", min="3")) == "2"
    assert invalid_value(_f(type="number")) is None
    assert invalid_value(_f(type="text")) is None


def test_skip_reasons() -> None:
    sub = {"text": "Go"}
    assert "password" in skip_reason({"fields": [_f(type="password")], "submit": sub})
    assert "file" in skip_reason({"fields": [_f(type="file")], "submit": sub})
    assert "submit" in skip_reason({"fields": [_f()], "submit": None})
    assert "editable" in skip_reason({"fields": [_f(type="hidden")], "submit": sub})
    assert skip_reason({"fields": [_f()], "submit": sub}) is None


# ------------------------------------------------------------------ tiny app
PAGE = """<!doctype html><html><body><h1>Test app</h1>
<form id="boom" method="POST" action="/boom"><input name="title" placeholder="Title"><button type="submit">Save</button></form>
<form id="mail" method="POST" action="/ok"><input id="em" type="email" name="email" required><button type="submit">Subscribe</button></form>
<form id="danger" method="POST" action="/danger"><input name="reason"><button type="submit">Delete account</button></form>
<form id="pw" method="POST" action="/pw"><input type="password" name="p"><button type="submit">Go</button></form>
</body></html>"""


class _H(BaseHTTPRequestHandler):
    posts: list[str] = []

    def log_message(self, *a):  # noqa: D401
        pass

    def _send(self, code: int, body: str) -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._send(200, PAGE)

    def do_POST(self):  # noqa: N802
        _H.posts.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
        self._send(500, "Internal Server Error") if self.path == "/boom" else self._send(200, "<p>ok saved</p>")


@pytest.fixture()
def app():
    _H.posts = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/"
    finally:
        srv.shutdown()
        srv.server_close()


def _run(url: str, submit: bool, read_only: bool = False):
    cfg = ExecutionConfig()
    cfg.headless = True
    cfg.read_only = read_only
    port = url.rsplit(":", 1)[-1].strip("/")
    cfg.allowed_hosts = [f"127.0.0.1:{port}"]
    safety = SafetyPolicyEngine(cfg)
    safety.pin_target(url)
    browser = BrowserEngine(config=cfg, request_validator=lambda u, m, n: safety.validate_network_request(u, m, n).allowed)
    browser.start()
    try:
        browser.navigate(url)
        return FormTester(safety, ERR, submit_forms=submit, max_forms=5).test_screen(browser, "Home")
    finally:
        browser.close()


def _by(results, needle):
    return [r for r in results if needle in r.label]


def test_server_500_is_reported_as_failure(app: str) -> None:
    res = _run(app, submit=True)
    valid = _by(res, "boom': valid submit")[0]
    assert not valid.ok and "500" in valid.detail


def test_malformed_email_is_rejected_and_required_blocks_empty_submit(app: str) -> None:
    res = _run(app, submit=False)
    fmt = _by(res, "rejects invalid email")[0]
    assert fmt.ok and "rejected" in fmt.detail
    empty = _by(res, "mail': empty submit")[0]
    assert empty.ok and "required field" in empty.detail
    assert "/ok" not in _H.posts  # browser validation stopped it: nothing was sent


def test_post_forms_are_not_sent_without_submit_flag_and_unsafe_forms_never(app: str) -> None:
    res = _run(app, submit=False)
    assert _H.posts == []
    skipped = [r for r in res if r.skipped]
    assert any("password" in r.detail for r in skipped)
    assert any("safety policy" in r.detail and "danger" in r.label for r in skipped)
    _run(app, submit=True)
    assert "/boom" in _H.posts and "/ok" in _H.posts  # ordinary forms are exercised
    assert "/danger" not in _H.posts and "/pw" not in _H.posts  # destructive / password forms never are


def test_read_only_environment_skips_every_post_form(app: str) -> None:
    _run(app, submit=True, read_only=True)
    assert _H.posts == []
