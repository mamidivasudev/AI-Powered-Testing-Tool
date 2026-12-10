"""Regression tests for the full-repository audit (security, recorder secrets, crawler accuracy, UI state)."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from config.settings import ExecutionConfig
from core.agent.menu_crawler import _PAGE_ERROR_RE, AuthenticatedMenuExplorer
from core.browser.engine import BrowserEngine
from core.models import ObservedElement, PageObservation, ToolCallRequest
from core.recording.builder import RecordingBuilder, is_password_like
from core.recording.manual_recorder import ManualRecorder
from core.safety.policy import SafetyPolicyEngine
from services.backup.service import BackupService
from services.projects.store import ProjectStore, default_projects


# --------------------------------------------------------------------------- backup restore (zip-slip)
def _make_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_restore_rejects_traversal_absolute_and_unknown_members(tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    outside = tmp_path / "evil.txt"
    absolute = str(tmp_path / "abs_evil.txt")
    z = _make_zip(
        tmp_path / "b.zip",
        {
            "projects.json": b"[]",
            "reports/report_abc.json": b"{}",
            "../evil.txt": b"x",
            absolute: b"x",
            "C:/Windows/evil.txt": b"x",
            "sessions/cookie.json": b"x",  # not something export_backup() produces
            "reports/../../evil2.txt": b"x",
        },
    )
    restored = BackupService(storage).restore_backup(z)
    assert sorted(restored) == ["projects.json", "reports/report_abc.json"]
    assert (storage / "projects.json").read_bytes() == b"[]"
    assert not outside.exists()
    assert not Path(absolute).exists()
    assert not (storage / "sessions").exists()


def test_backup_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "reports").mkdir(parents=True)
    (src / "projects.json").write_text("[1]", encoding="utf-8")
    (src / "reports" / "report_1.json").write_text("{}", encoding="utf-8")
    zip_path = BackupService(src).export_backup(tmp_path / "out.zip")
    dst = tmp_path / "dst"
    assert sorted(BackupService(dst).restore_backup(zip_path)) == ["projects.json", "reports/report_1.json"]


# --------------------------------------------------------------------------- safety policy
def _obs_with(el: ObservedElement) -> PageObservation:
    return PageObservation(url="http://127.0.0.1:8000/", elements=[el])


@pytest.mark.parametrize("tool", ["click", "double_click", "right_click", "hover"])
def test_destructive_guard_covers_every_pointer_action(tool: str) -> None:
    el = ObservedElement(ref="e1", tag="button", text="Delete all patients", accessible_name="Delete all patients")
    engine = SafetyPolicyEngine(ExecutionConfig())
    decision = engine.validate_tool_call(ToolCallRequest(tool_name=tool, arguments={"element_ref": "e1"}), _obs_with(el))
    assert not decision.allowed


def test_double_click_obeys_form_submit_policy() -> None:
    el = ObservedElement(ref="e1", tag="button", text="Go", attributes={"type": "submit"})
    cfg = ExecutionConfig()
    cfg.allow_form_submit = False
    decision = SafetyPolicyEngine(cfg).validate_tool_call(
        ToolCallRequest(tool_name="double_click", arguments={"element_ref": "e1"}), _obs_with(el)
    )
    assert not decision.allowed


def test_mask_secrets_covers_url_encoded_forms() -> None:
    secrets = {"TEST_PASSWORD": "p@ss word&1"}
    text = "GET http://x/login?pw=p%40ss%20word%261 and p%40ss+word%261 and p@ss word&1"
    masked = SafetyPolicyEngine.mask_secrets(text, secrets)
    assert "p%40ss" not in masked and "p@ss" not in masked
    assert masked.count("***") == 3


# --------------------------------------------------------------------------- recorder secrets
def test_is_password_like_uses_technical_identifiers_only() -> None:
    assert is_password_like("password")
    assert is_password_like("text", "user_password")
    assert is_password_like("text", "", "txtPwd")
    assert not is_password_like("text", "email", "reset-email")  # human labels are not consulted


def test_text_type_password_field_is_never_recorded_raw() -> None:
    """Show-password toggles flip type=password to type=text; the value must still be masked."""
    el = ObservedElement(
        ref="m1",
        tag="input",
        input_type="text",
        attributes={"name": "password", "id": "pw"},
        candidate_locators=["#pw"],
    )
    builder = RecordingBuilder("http://127.0.0.1:8000/login", source="manual")
    step = builder.record_step("fill", el, "hunter2-secret")
    assert step is not None
    assert step.value == "{{TEST_PASSWORD}}"


def test_manual_recorder_masks_known_secret_typed_into_any_field() -> None:
    rec = ManualRecorder(secrets={"TEST_PASSWORD": "S3cret!pw"})
    rec.builder = RecordingBuilder("http://127.0.0.1:8000/", source="manual", secrets=rec._secrets)
    rec._on_js_event(
        None,
        {
            "action": "fill",
            "value": "S3cret!pw",
            "url": "http://127.0.0.1:8000/",
            "element": {
                "tag": "input",
                "input_type": "text",
                "attributes": {"name": "q"},
                "accessible_name": "Search",
                "label": "",
                "placeholder": "",
                "text": "",
                "role": "",
            },
        },
    )
    assert [s.value for s in rec.builder._steps] == ["{{TEST_PASSWORD}}"]


def test_manual_recorder_undo_is_safe_and_reports_result() -> None:
    rec = ManualRecorder()
    assert rec.undo_last_step() is False
    rec.builder = RecordingBuilder("http://127.0.0.1:8000/", source="manual")
    rec.builder.record_step("press_key", None, "Enter")
    assert rec.undo_last_step() is True
    assert rec.step_count == 0


# --------------------------------------------------------------------------- crawler accuracy
@pytest.mark.parametrize(
    "text",
    [
        "Total revenue $500 this month",
        "500 patients registered, 404 appointments today",
        "Welcome back. You have 5000 points",
    ],
)
def test_page_error_regex_ignores_legitimate_numbers(text: str) -> None:
    assert _PAGE_ERROR_RE.search(text) is None


@pytest.mark.parametrize(
    "text",
    ["404 Not Found", "Error 500", "Internal Server Error", "HTTP 503", "Oops! Something went wrong", "Uncaught TypeError"],
)
def test_page_error_regex_detects_real_error_pages(text: str) -> None:
    assert _PAGE_ERROR_RE.search(text) is not None


def test_menu_safety_checks_href_not_only_label() -> None:
    safe = AuthenticatedMenuExplorer._is_safe_menu
    assert not safe("Account", "#/logout", "app.test")
    assert not safe("Profile", "/users/delete?id=1", "app.test")
    assert not safe("Docs", "https://other.example/x", "app.test")
    assert safe("Patients", "#/patients", "app.test")


# --------------------------------------------------------------------------- browser engine bookkeeping
def _fake_request(failure: str | None, method: str = "GET", url: str = "http://127.0.0.1:8000/api") -> SimpleNamespace:
    return SimpleNamespace(method=method, url=url, failure=failure)


def test_aborted_requests_are_not_reported_as_failures() -> None:
    eng = BrowserEngine()
    eng._on_request_failed(_fake_request("net::ERR_ABORTED"))
    eng._on_request_failed(_fake_request("net::ERR_CONNECTION_REFUSED"))
    assert eng.failed_requests == ["GET http://127.0.0.1:8000/api"]


def test_http_error_responses_are_tracked_for_api_calls_only() -> None:
    eng = BrowserEngine()

    def resp(status: int, rtype: str) -> SimpleNamespace:
        req = SimpleNamespace(method="GET", resource_type=rtype)
        return SimpleNamespace(status=status, url="http://127.0.0.1:8000/x", request=req)

    eng._on_response(resp(500, "xhr"))
    eng._on_response(resp(404, "image"))  # missing favicon / image must not fail a menu
    eng._on_response(resp(200, "fetch"))
    assert eng.http_errors == ["500 GET http://127.0.0.1:8000/x"]


def test_route_handler_fails_closed_when_validator_raises() -> None:
    def boom(*_: object) -> bool:
        raise RuntimeError("validator bug")

    eng = BrowserEngine(request_validator=boom)
    calls: list[str] = []
    route = SimpleNamespace(
        request=SimpleNamespace(url="http://x/", method="GET", is_navigation_request=lambda: True),
        continue_=lambda: calls.append("continue"),
        abort=lambda: calls.append("abort"),
    )
    eng._handle_route(route)
    assert calls == ["abort"]


# --------------------------------------------------------------------------- persistence
def test_project_store_keeps_corrupt_file_and_saves_atomically(tmp_path: Path) -> None:
    path = tmp_path / "projects.json"
    path.write_text("{ not json", encoding="utf-8")
    store = ProjectStore(path=path)
    assert store.load()[0].name == default_projects()[0].name
    assert (tmp_path / "projects.json.corrupt").read_text(encoding="utf-8") == "{ not json"
    projects = store.load()
    store.save(projects)
    assert not (tmp_path / "projects.json.tmp").exists()
    assert ProjectStore(path=path).load()[0].name == projects[0].name


# --------------------------------------------------------------------------- UI state
def _screen():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    assert app is not None
    return MainWindow()


def test_running_state_disables_every_entry_point_and_restores() -> None:
    win = _screen()
    try:
        ai = win.ai_testing
        ai._set_running(True)
        assert not any(
            b.isEnabled() for b in (ai.start_btn, ai.plan_btn, ai.explore_btn, ai.discover_btn, ai.record_btn)
        )
        assert ai.pause_btn.isEnabled() and ai.stop_btn.isEnabled()
        ai._set_running(False)
        assert all(b.isEnabled() for b in (ai.start_btn, ai.explore_btn, ai.discover_btn, ai.record_btn))
        assert not ai.pause_btn.isEnabled() and not ai.stop_btn.isEnabled()
    finally:
        win.close()


def test_demo_server_origin_match_is_exact_not_prefix() -> None:
    win = _screen()
    try:
        ai = win.ai_testing
        ai._demo_server = SimpleNamespace(base_url="http://127.0.0.1:8000", stop=lambda: None)  # type: ignore[assignment]
        assert ai._demo_host_for("http://127.0.0.1:8000/login") == "127.0.0.1:8000"
        assert ai._demo_host_for("http://127.0.0.1:80001/login") == ""  # old startswith() accepted this
        assert ai._demo_host_for("http://127.0.0.1:8000.evil.test/") == ""
        assert ai._demo_host_for("http://127.0.0.1:notaport/") == ""
    finally:
        win.close()


def test_failed_explore_step_is_marked_in_timeline() -> None:
    win = _screen()
    try:
        ai = win.ai_testing
        ai._on_event({"type": "step", "step_number": 1, "label": "ok menu", "ok": True})
        ai._on_event({"type": "step", "step_number": 2, "label": "bad menu", "ok": False})
        assert ai.timeline_list.item(0).text().startswith("✓")
        assert ai.timeline_list.item(1).text().startswith("✗")
    finally:
        win.close()


def test_sync_with_db_clears_deleted_active_test_case() -> None:
    win = _screen()
    try:
        ai = win.ai_testing
        ai._active_test_case_id = 987654  # no such test case
        ai.sync_with_db()
        assert ai._active_test_case_id is None
        assert ai._active_recording is None
        assert ai.rec_badge.text() == "Recording: none"
    finally:
        win.close()


# --------------------------------------------------------------------------- suite environment scoping
def test_suite_run_applies_environment_safety_rules() -> None:
    from config.settings import AppSettings
    from services.projects.store import EnvironmentProfile
    from ui.screens.test_management import TestSuitesScreen

    settings = AppSettings()
    settings.execution.allow_destructive = True
    env = EnvironmentProfile(
        name="Production",
        allowed_hosts=["prod.example.com"],
        allowed_asset_hosts=["cdn.example.com"],
        read_only=True,
        allow_destructive=True,  # ignored: read-only wins
        require_approval_for_sensitive=True,
    )
    TestSuitesScreen._apply_environment(settings, env, ["extra.example.com"])
    ex = settings.execution
    assert ex.allowed_hosts == ["prod.example.com", "extra.example.com"]  # global hosts are not inherited
    assert "cdn.example.com" in ex.allowed_asset_hosts
    assert ex.read_only and not ex.allow_destructive and ex.require_approval_for_sensitive


def test_suite_screen_lists_environments_and_resolves_selection(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from database.repositories.db import DatabaseManager
    from ui.screens.test_management import TestSuitesScreen

    _ = QApplication.instance() or QApplication([])
    store = ProjectStore(path=tmp_path / "projects.json")
    scr = TestSuitesScreen(DatabaseManager(db_path=tmp_path / "s.db"), project_store=store)
    try:
        scr.refresh()
        assert scr.run_env_combo.count() == 1 + len(store.load()[0].environments)
        assert scr._selected_environment() is None
        scr.run_env_combo.setCurrentIndex(scr.run_env_combo.findText("Hospital Management / Production"))
        proj, env = scr._selected_environment()  # type: ignore[misc]
        assert proj == "Hospital Management" and env.read_only
        scr.refresh()  # selection survives a refresh
        assert scr.run_env_combo.currentText().endswith("Production")
    finally:
        scr.close()


def test_explore_form_options_enable_rules() -> None:
    win = _screen()
    try:
        ai = win.ai_testing
        assert not ai.deep_chk.isChecked() and not ai.submit_chk.isEnabled()
        ai.deep_chk.setChecked(True)
        assert ai.submit_chk.isEnabled()
        ai.submit_chk.setChecked(True)
        ai._set_running(True)  # cannot change options mid-run
        assert not ai.deep_chk.isEnabled() and not ai.submit_chk.isEnabled()
        ai._set_running(False)
        assert ai.deep_chk.isEnabled() and ai.submit_chk.isEnabled()
        ai.deep_chk.setChecked(False)  # turning forms off also clears the data-changing option
        assert not ai.submit_chk.isChecked() and not ai.submit_chk.isEnabled()
    finally:
        win.close()


def test_nothing_is_saved_option_excludes_submitting_data() -> None:
    win = _screen()
    try:
        ai = win.ai_testing
        ai.deep_chk.setChecked(True)
        ai.submit_chk.setChecked(True)
        ai.interact_chk.setChecked(True)
        assert not ai.submit_chk.isChecked() and not ai.submit_chk.isEnabled()
        ai.interact_chk.setChecked(False)
        assert ai.submit_chk.isEnabled() and not ai.submit_chk.isChecked()
    finally:
        win.close()
