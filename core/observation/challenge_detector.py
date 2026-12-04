"""Deterministic CAPTCHA, OTP/MFA, and expired-session detector (never bypasses challenges)."""

from __future__ import annotations

from pydantic import BaseModel
from playwright.sync_api import Page


_GOOGLE_TEST_SITEKEY = "6LeIxAcTAAAAAJcZVRqyHh71UMIEGNQ_MXjiZKhI"


class ChallengeDetection(BaseModel):
    """Result of inspecting a page for human-verification challenges."""

    detected: bool = False
    challenge_type: str = ""  # recaptcha_v2 | recaptcha_v3 | hcaptcha | turnstile | otp_mfa | session_expired
    details: str = ""
    is_official_qa_test_key: bool = False


_DETECT_SCRIPT = """() => {
  const recaptchaV2Frame = document.querySelector('iframe[src*="recaptcha/api2"], iframe[src*="recaptcha/enterprise"], .g-recaptcha');
  const recaptchaScript = document.querySelector('script[src*="recaptcha/api.js"], .grecaptcha-badge');
  const hcaptchaEl = document.querySelector('iframe[src*="hcaptcha.com"], .h-captcha');
  const turnstileEl = document.querySelector('iframe[src*="challenges.cloudflare.com"], .cf-turnstile');
  const sitekeyEl = document.querySelector('[data-sitekey]');
  const sitekey = sitekeyEl ? (sitekeyEl.getAttribute('data-sitekey') || '') : '';
  // OTP field: explicit autocomplete hint, or a *token* "otp" in name/id (not "footprint", "depot"...)
  const otpRe = /(^|[_\\-\\[\\s.])(otp|totp|mfa|2fa)($|[_\\-\\]\\s.])/i;
  const isShown = (e) => { const r = e.getBoundingClientRect(); const st = getComputedStyle(e); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const otpEl = Array.from(document.querySelectorAll('input')).find((e) =>
    isShown(e) && (e.getAttribute('autocomplete') === 'one-time-code' || otpRe.test(e.name || '') || otpRe.test(e.id || '')));
  const bodyText = (document.body ? document.body.innerText : '').toLowerCase();
  return {
    hasV2: Boolean(recaptchaV2Frame),
    hasV3: Boolean(recaptchaScript),
    hasHcaptcha: Boolean(hcaptchaEl),
    hasTurnstile: Boolean(turnstileEl),
    sitekey,
    hasOtp: Boolean(otpEl),
    hasExpiredText: bodyText.includes('session expired') || bodyText.includes('please log in again')
  };
}"""


class ChallengeDetector:
    """Detects CAPTCHA, OTP/MFA, and session expiry without attempting any bypass."""

    def detect(self, page: Page) -> ChallengeDetection:
        try:
            res = page.evaluate(_DETECT_SCRIPT)
        except Exception:  # noqa: BLE001
            return ChallengeDetection(detected=False)

        sitekey = str(res.get("sitekey", ""))
        is_qa_key = sitekey == _GOOGLE_TEST_SITEKEY

        if res.get("hasV2"):
            return ChallengeDetection(
                detected=True,
                challenge_type="recaptcha_v2",
                details="Google reCAPTCHA v2 challenge detected on page",
                is_official_qa_test_key=is_qa_key,
            )
        if res.get("hasHcaptcha"):
            return ChallengeDetection(
                detected=True,
                challenge_type="hcaptcha",
                details="hCaptcha challenge detected on page",
            )
        if res.get("hasTurnstile"):
            return ChallengeDetection(
                detected=True,
                challenge_type="turnstile",
                details="Cloudflare Turnstile challenge detected on page",
            )
        if res.get("hasV3") and not (res.get("hasOtp") or res.get("hasExpiredText")):
            # reCAPTCHA v3 / badge is invisible and needs no human action: informational only.
            return ChallengeDetection(
                detected=False,
                challenge_type="recaptcha_v3",
                details="Invisible reCAPTCHA v3 badge present (no human action required)",
                is_official_qa_test_key=is_qa_key,
            )
        if res.get("hasOtp"):
            return ChallengeDetection(
                detected=True,
                challenge_type="otp_mfa",
                details="OTP / MFA verification input detected on page",
            )
        if res.get("hasExpiredText"):
            return ChallengeDetection(
                detected=True,
                challenge_type="session_expired",
                details="Expired session detected; re-authentication required",
            )
        return ChallengeDetection(detected=False)
