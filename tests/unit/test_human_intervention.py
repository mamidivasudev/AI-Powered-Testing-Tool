"""Tests for CAPTCHA/MFA detection, HumanInterventionManager, and Playwright session storage."""

from __future__ import annotations

from pathlib import Path

from config.settings import ExecutionConfig
from core.approvals.intervention import (
    HumanInterventionManager,
    InterventionOutcome,
    InterventionRequest,
    InterventionType,
)
from core.browser.engine import BrowserEngine
from core.browser.session_store import SessionStore
from core.observation.challenge_detector import ChallengeDetector


def test_challenge_detector_identifies_captcha_qa_test_key_and_otp() -> None:
    browser = BrowserEngine(config=ExecutionConfig(headless=True))
    detector = ChallengeDetector()
    try:
        browser.start()
        # Official Google QA test sitekey on a local synthetic page
        browser.page.set_content(
            '<div class="g-recaptcha" data-sitekey="6LeIxAcTAAAAAJcZVRqyHh71UMIEGNQ_MXjiZKhI"></div>'
        )
        res = detector.detect(browser.page)
        assert res.detected is True
        assert res.challenge_type == "recaptcha_v2"
        assert res.is_official_qa_test_key is True

        browser.page.set_content('<div class="cf-turnstile"></div>')
        res2 = detector.detect(browser.page)
        assert res2.detected is True and res2.challenge_type == "turnstile"

        browser.page.set_content('<input autocomplete="one-time-code" id="otp">')
        res3 = detector.detect(browser.page)
        assert res3.detected is True and res3.challenge_type == "otp_mfa"

        browser.page.set_content('<p>Your session expired. Please log in again.</p>')
        res4 = detector.detect(browser.page)
        assert res4.detected is True and res4.challenge_type == "session_expired"
    finally:
        browser.close()


def test_human_intervention_manager_blocks_without_callback_and_records_events() -> None:
    no_cb = HumanInterventionManager(callback=None, default_timeout_sec=60)
    assert (
        no_cb.request_intervention(InterventionType.CAPTCHA, "reCAPTCHA v2", "http://127.0.0.1/login")
        == InterventionOutcome.BLOCKED
    )
    assert len(no_cb.events) == 1

    seen: list[InterventionRequest] = []

    def complete_cb(req: InterventionRequest) -> InterventionOutcome:
        seen.append(req)
        return InterventionOutcome.COMPLETED

    mgr = HumanInterventionManager(callback=complete_cb, default_timeout_sec=90)
    out = mgr.request_intervention(InterventionType.OTP_MFA, "Enter OTP", "http://127.0.0.1/mfa")
    assert out == InterventionOutcome.COMPLETED
    assert seen[0].timeout_sec == 90
    assert mgr.events[0].outcome == InterventionOutcome.COMPLETED


def test_session_store_save_and_reuse(tmp_path: Path) -> None:
    store = SessionStore(base_dir=tmp_path)
    b1 = BrowserEngine(config=ExecutionConfig(headless=True))
    try:
        b1.start()
        b1.page.set_content("<script>localStorage.setItem('qa_token', 'abc123');</script>")
        saved = store.save_context_state(b1._context, "hms_qa")  # type: ignore[arg-type]
        assert saved.exists()
    finally:
        b1.close()

    b2 = BrowserEngine(config=ExecutionConfig(headless=True), storage_state_path=store.path_for("hms_qa"))
    try:
        b2.start()
        assert store.exists("hms_qa")
    finally:
        b2.close()
        store.clear("hms_qa")
        assert not store.exists("hms_qa")
