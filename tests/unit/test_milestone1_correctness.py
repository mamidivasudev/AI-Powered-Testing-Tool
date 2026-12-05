"""Milestone 1 unit tests: negative/regex specs, assertion version consistency, strict Replay Only, UI editor."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from config.settings import AppSettings
from core.agent.runner import run_test_case
from core.models import (
    AssertionSpec,
    AssertionType,
    ExecutionStatus,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from core.planner.planner import _spec_from_expected
from core.replay.engine import resolve_replay_assertions
from database.repositories.db import DatabaseManager
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService
from ui.screens.test_management import ViewStepsDialog


def test_expected_prefix_parsing_supports_negative_and_regex() -> None:
    s1 = _spec_from_expected("A1", "not_contains:Invalid username")
    assert s1.assertion_type == AssertionType.TEXT_NOT_CONTAINS
    assert s1.expected_value == "Invalid username"

    s2 = _spec_from_expected("A2", "!:Error occurred")
    assert s2.assertion_type == AssertionType.TEXT_NOT_CONTAINS
    assert s2.expected_value == "Error occurred"

    s3 = _spec_from_expected("A3", "regex:PAT-\\d+")
    assert s3.assertion_type == AssertionType.TEXT_REGEX
    assert s3.expected_value == "PAT-\\d+"

    s4 = _spec_from_expected("A4", "url_equals:http://127.0.0.1/dashboard")
    assert s4.assertion_type == AssertionType.URL_EQUALS


def test_resolve_replay_assertions_respects_updated_expected_results() -> None:
    rec = Recording(
        base_url="http://127.0.0.1/login",
        steps=[RecordedStep(step_id="s1", index=1, action="click")],
        assertions=[
            AssertionSpec(
                assertion_id="A_STEP",
                assertion_type=AssertionType.URL_MATCH,
                expected_value="/login",
                step_id="s1",
            ),
            AssertionSpec(
                assertion_id="A_OLD",
                assertion_type=AssertionType.TEXT_CONTAINS,
                expected_value="Old Dashboard",
            ),
            AssertionSpec(
                assertion_id="A_OFF",
                assertion_type=AssertionType.TEXT_CONTAINS,
                expected_value="Ignored",
                enabled=False,
            ),
        ],
    )
    resolved, notes = resolve_replay_assertions(rec, expected_results=["Welcome to HMS Dashboard"])
    ids = [s.assertion_id for s in resolved]
    assert "A_STEP" in ids
    assert "A_OFF" not in ids
    assert any(s.expected_value == "Welcome to HMS Dashboard" for s in resolved)
    assert any("Updated expected_results" in n for n in notes)


def test_replay_only_never_invokes_ai_fallback(tmp_path: Path, monkeypatch) -> None:
    db = DatabaseManager(db_path=tmp_path / "m1.db")
    tc = TestCaseService(db).create(
        name="Strict Replay",
        instruction="Click missing",
        expected_results="Done",
        url="http://127.0.0.1/login",
    )
    rec = Recording(
        base_url="http://127.0.0.1/login",
        steps=[
            RecordedStep(
                index=1,
                action="click",
                locators=[RecordedLocator(strategy="css", value="#missing")],
            )
        ],
    )
    RecordingService(db).save(tc.id, rec, make_active=True)

    captured: dict[str, object] = {}

    def fake_run(self, **kwargs):  # type: ignore[no-untyped-def]
        captured["fallback"] = kwargs.get("fallback_orchestrator")
        from core.models import ExecutionReport

        return ExecutionReport(
            run_id="r1",
            objective="Strict Replay",
            url="http://127.0.0.1/login",
            status=ExecutionStatus.INCOMPLETE,
            mode="replay",
            started_at="2026-12-05T10:00:00",
        )

    monkeypatch.setattr("core.replay.engine.ReplayEngine.run", fake_run)
    settings = AppSettings()
    settings.execution.allow_ai_fallback = True
    rep = run_test_case(tc, mode="replay", db=db, settings=settings)
    assert rep.status == ExecutionStatus.INCOMPLETE
    assert captured["fallback"] is None


def test_view_steps_dialog_edits_and_saves_assertions(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    db = DatabaseManager(db_path=tmp_path / "ui.db")
    tc = TestCaseService(db).create(name="UI Assert", instruction="Login", expected_results="Welcome")
    rec = Recording(
        base_url="http://127.0.0.1/login",
        steps=[RecordedStep(step_id="st1", index=1, action="click")],
        assertions=[
            AssertionSpec(
                assertion_id="A1",
                assertion_type=AssertionType.TEXT_CONTAINS,
                expected_value="Welcome",
            )
        ],
    )
    saved = RecordingService(db).save(tc.id, rec, make_active=True)

    dlg = ViewStepsDialog(saved, RecordingService(db))
    try:
        assert dlg.assert_table.rowCount() == 1
        dlg.rec.assertions.append(
            AssertionSpec(
                assertion_id="A2",
                assertion_type=AssertionType.TEXT_NOT_CONTAINS,
                expected_value="Error",
                step_id="st1",
                hard=False,
            )
        )
        dlg._populate_assertions()
        assert dlg.assert_table.rowCount() == 2
        dlg._save()
    finally:
        dlg.close()

    reloaded = RecordingService(db).get_active(tc.id)
    assert reloaded is not None
    assert len(reloaded.assertions) == 2
    assert reloaded.assertions[1].step_id == "st1"
    assert reloaded.assertions[1].hard is False
