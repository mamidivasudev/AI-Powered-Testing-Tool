"""Unit tests for RecordingBuilder, locator ranking, fingerprint matching, RecordingService, and exporters."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.models import (
    AssertionSpec,
    AssertionType,
    Goal,
    ObservedElement,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from core.recording.builder import RecordingBuilder, build_locators_from_element
from core.recording.exporters import (
    export_playwright_python,
    export_recording_json,
    import_recording_json,
)
from core.replay.engine import fingerprint_matches
from database.repositories.db import DatabaseManager
from services.recordings.service import RecordingService, validate_recording_secret_free
from services.test_cases.service import TestCaseService


def test_recording_builder_placeholders_dedupe_and_skips() -> None:
    user_el = ObservedElement(
        ref="e1",
        tag="input",
        input_type="text",
        placeholder="Username",
        candidate_locators=["#username", 'input[placeholder="Username"]'],
    )
    pw_el = ObservedElement(
        ref="e2",
        tag="input",
        input_type="password",
        placeholder="Password",
        candidate_locators=["#password"],
    )
    btn_el = ObservedElement(
        ref="e3",
        tag="button",
        role="button",
        text="Login",
        accessible_name="Login",
        candidate_locators=['[data-testid="login-button"]', 'role=button[name="Login"]', "#login"],
    )

    builder = RecordingBuilder(
        base_url="http://127.0.0.1:8000/login",
        secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "SecretPassword!"},
        dataset_row={"patient_name": "Kavya"},
    )
    # Skipped read-only tools
    assert builder.record_step("inspect_page") is None
    assert builder.record_step("verify_text") is None
    assert builder.record_step("read_text", user_el) is None

    # Consecutive fills on same element dedupe to last value
    builder.record_step("fill", user_el, "wrong", "http://127.0.0.1:8000/login", "http://127.0.0.1:8000/login")
    builder.record_step("fill", user_el, "demo", "http://127.0.0.1:8000/login", "http://127.0.0.1:8000/login")
    builder.record_step("fill", pw_el, "SecretPassword!", "http://127.0.0.1:8000/login", "http://127.0.0.1:8000/login")
    builder.record_step("click", btn_el, "", "http://127.0.0.1:8000/login", "http://127.0.0.1:8000/dashboard")

    goals = [
        Goal(
            goal_id="G1",
            description="Verify dashboard",
            assertion=AssertionSpec(assertion_id="A1", assertion_type=AssertionType.TEXT_CONTAINS, expected_value="Welcome"),
        )
    ]
    rec = builder.finalize(goals)
    assert len(rec.steps) == 3
    assert rec.steps[0].value == "{{TEST_USERNAME}}"
    assert rec.steps[1].value == "{{TEST_PASSWORD}}"
    assert "SecretPassword!" not in rec.model_dump_json()
    assert rec.steps[2].url_after == "/dashboard"
    assert rec.steps[2].wait_after == "url_change"
    assert rec.placeholders == ["TEST_USERNAME", "TEST_PASSWORD"]
    assert len(rec.assertions) == 1


def test_locator_ranking_max_6_and_fingerprint_matching() -> None:
    el = ObservedElement(
        ref="e1",
        tag="button",
        role="button",
        accessible_name="Sign In",
        candidate_locators=[
            '[data-testid="signin"]',
            'role=button[name="Sign In"]',
            "#signin",
            'button[name="signin"]',
            'button[placeholder="Sign In"]',
            'button:has-text("Sign In")',
            "#extra > button",
        ],
    )
    locs = build_locators_from_element(el)
    assert len(locs) == 6
    assert [l.strategy for l in locs] == ["testid", "role", "id", "name", "placeholder", "text"]

    fp = {"tag": "button", "input_type": "", "accessible_name": "Login"}
    assert fingerprint_matches(fp, {"tag": "button", "input_type": "", "accessible_name": "Login"}) is True
    assert fingerprint_matches(fp, {"tag": "a", "input_type": "", "accessible_name": "Login"}) is False
    assert fingerprint_matches(fp, {"tag": "button", "input_type": "", "accessible_name": "Delete All"}) is False


def test_recording_service_crud_cascade_and_secret_rejection(tmp_path: Path) -> None:
    db = DatabaseManager(db_path=tmp_path / "rec.db")
    tc_svc = TestCaseService(db)
    rec_svc = RecordingService(db)
    tc = tc_svc.create("Login", "Login", "Welcome", url="http://127.0.0.1/login")

    r1 = Recording(
        base_url="http://127.0.0.1/login",
        steps=[
            RecordedStep(
                index=1,
                action="fill",
                locators=[RecordedLocator(strategy="id", value="#password")],
                value="{{TEST_PASSWORD}}",
                element_fingerprint={"tag": "input", "input_type": "password"},
            )
        ],
    )
    saved1 = rec_svc.save(tc.id, r1, make_active=True)
    saved2 = rec_svc.save(tc.id, r1, make_active=True)
    assert saved1.version == 1 and saved2.version == 2
    assert rec_svc.get_active(tc.id).id == saved2.id  # type: ignore[union-attr]

    rec_svc.activate(saved1.id)  # type: ignore[arg-type]
    assert rec_svc.get_active(tc.id).id == saved1.id  # type: ignore[union-attr]

    # Raw password must be rejected
    tampered = r1.model_copy(deep=True)
    tampered.steps[0].value = "raw_secret_123"
    with pytest.raises(ValueError):
        validate_recording_secret_free(tampered)

    # Cascade delete when test case is deleted
    tc_svc.delete(tc.id)
    assert rec_svc.list(tc.id) == []


def test_playwright_exporter_compiles_and_json_roundtrip() -> None:
    rec = Recording(
        base_url="http://127.0.0.1:8000/login",
        steps=[
            RecordedStep(
                index=1,
                action="fill",
                locators=[RecordedLocator(strategy="id", value="#username")],
                value="{{TEST_USERNAME}}",
            ),
            RecordedStep(
                index=2,
                action="fill",
                locators=[RecordedLocator(strategy="id", value="#password")],
                value="{{TEST_PASSWORD}}",
                element_fingerprint={"tag": "input", "input_type": "password"},
            ),
            RecordedStep(
                index=3,
                action="click",
                locators=[RecordedLocator(strategy="testid", value='[data-testid="login-button"]')],
            ),
        ],
        assertions=[
            AssertionSpec(
                assertion_id="A1",
                assertion_type=AssertionType.TEXT_CONTAINS,
                expected_value="Welcome to HMS Dashboard",
            )
        ],
    )
    script = export_playwright_python(rec)
    compile(script, "<exported_playwright>", "exec")
    assert "os.environ['TEST_USERNAME']" in script
    assert "os.environ['TEST_PASSWORD']" in script
    assert "expect(" in script

    round_tripped = import_recording_json(export_recording_json(rec))
    assert len(round_tripped.steps) == 3
    assert round_tripped.assertions[0].expected_value == "Welcome to HMS Dashboard"


def test_combobox_fingerprint_and_option_locators() -> None:
    from core.observation.dom_observer import _build_candidate_locators

    exp_fp = {
        "tag": "span",
        "role": "combobox",
        "accessible_name": "Development",
        "text": "Development",
        "label": "Environment",
    }
    live_fp = {
        "tag": "span",
        "role": "combobox",
        "accessible_name": "Qa",
        "text": "Qa",
        "label": "Environment",
    }
    assert fingerprint_matches(exp_fp, live_fp) is True

    # Different label should still reject
    assert fingerprint_matches(exp_fp, {**live_fp, "label": "Region"}) is False

    # Option role should prioritize role=option[name=...] and li:has-text(...) over dynamic IDs
    cands = _build_candidate_locators(
        {
            "tag": "li",
            "role": "option",
            "accessible_name": "Qa",
            "text": "Qa",
            "attributes": {"id": "pn_id_322_1"},
            "css_path": "#pn_id_322_1",
        }
    )
    assert cands[0] == 'role=option[name="Qa"]'
    assert 'li:has-text("Qa")' in cands
