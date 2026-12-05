"""Milestone 1 acceptance tests against live HMSDemoServer + Playwright."""

from __future__ import annotations

from config.settings import AppSettings
from core.models import (
    AssertionSpec,
    AssertionType,
    ExecutionStatus,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from core.replay.engine import ReplayEngine
from demo_application.server import HMSDemoServer


def _login_recording(base_url: str, assertions: list[AssertionSpec] | None = None) -> Recording:
    s1 = RecordedStep(
        step_id="s1",
        index=1,
        action="fill",
        locators=[RecordedLocator(strategy="css", value='input[name="username"]')],
        value="{{TEST_USERNAME}}",
    )
    s2 = RecordedStep(
        step_id="s2",
        index=2,
        action="fill",
        locators=[RecordedLocator(strategy="css", value='input[name="password"]')],
        value="{{TEST_PASSWORD}}",
    )
    s3 = RecordedStep(
        step_id="s3",
        index=3,
        action="click",
        locators=[RecordedLocator(strategy="css", value='button[type="submit"]')],
    )
    return Recording(
        base_url=f"{base_url}/login",
        source="manual",
        steps=[s1, s2, s3],
        assertions=assertions or [],
    )


def test_acceptance_scenarios_1_to_8_with_hms_demo() -> None:
    server = HMSDemoServer()
    base = server.start()
    settings = AppSettings()
    settings.execution.headless = True
    settings.execution.allow_ai_fallback = True
    engine = ReplayEngine(settings=settings)

    try:
        # Scenario 1: Valid login -> PASS
        rep1 = engine.run(
            recording=_login_recording(base),
            url=f"{base}/login",
            secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
            expected_results=["Welcome to HMS Dashboard"],
        )
        assert rep1.status == ExecutionStatus.PASS

        # Scenario 2 & 7: Invalid login + negative assertion (dashboard absent) -> PASS
        rep2 = engine.run(
            recording=_login_recording(base),
            url=f"{base}/login",
            secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "wrong"},
            expected_results=["Invalid credentials", "not_contains:Welcome to HMS Dashboard"],
        )
        assert rep2.status == ExecutionStatus.PASS

        # Scenario 4: Wrong expected result -> FAIL even though all actions succeeded
        rep4 = engine.run(
            recording=_login_recording(base),
            url=f"{base}/login",
            secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
            expected_results=["Nonexistent Dashboard Banner"],
        )
        assert rep4.status == ExecutionStatus.FAIL

        # Scenario 5: No assertions -> INCOMPLETE
        rep5 = engine.run(
            recording=_login_recording(base),
            url=f"{base}/login",
            secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
            expected_results=[],
        )
        assert rep5.status == ExecutionStatus.INCOMPLETE

        # Scenario 6a: Intermediate hard assertion failure -> FAIL immediately (before step 3)
        hard_step_rec = _login_recording(
            base,
            assertions=[
                AssertionSpec(
                    assertion_id="A_STEP2_HARD",
                    assertion_type=AssertionType.TEXT_CONTAINS,
                    expected_value="Text That Does Not Exist",
                    step_id="s2",
                    hard=True,
                ),
                AssertionSpec(
                    assertion_id="A_FINAL",
                    assertion_type=AssertionType.TEXT_CONTAINS,
                    expected_value="Welcome to HMS Dashboard",
                ),
            ],
        )
        rep6a = engine.run(
            recording=hard_step_rec,
            url=f"{base}/login",
            secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
        )
        assert rep6a.status == ExecutionStatus.FAIL
        assert rep6a.total_actions == 2  # stopped right after step 2

        # Scenario 6b: Intermediate soft assertion failure -> continues to step 3, still FAIL overall
        soft_step_rec = _login_recording(
            base,
            assertions=[
                AssertionSpec(
                    assertion_id="A_STEP2_SOFT",
                    assertion_type=AssertionType.TEXT_CONTAINS,
                    expected_value="Text That Does Not Exist",
                    step_id="s2",
                    hard=False,
                ),
                AssertionSpec(
                    assertion_id="A_FINAL",
                    assertion_type=AssertionType.TEXT_CONTAINS,
                    expected_value="Welcome to HMS Dashboard",
                ),
            ],
        )
        rep6b = engine.run(
            recording=soft_step_rec,
            url=f"{base}/login",
            secrets={"TEST_USERNAME": "demo", "TEST_PASSWORD": "demo123"},
        )
        assert rep6b.status == ExecutionStatus.FAIL
        assert rep6b.total_actions == 3  # continued to final step

        # Scenario 8: Strict Replay Only with unresolvable locator -> no AI fallback
        broken_rec = Recording(
            base_url=f"{base}/login",
            steps=[
                RecordedStep(
                    index=1,
                    action="click",
                    locators=[RecordedLocator(strategy="css", value="#does-not-exist-anywhere")],
                )
            ],
        )
        rep8 = engine.run(
            recording=broken_rec,
            url=f"{base}/login",
            expected_results=["Welcome to HMS Dashboard"],
            fallback_orchestrator=None,
        )
        assert rep8.status == ExecutionStatus.INCOMPLETE
        assert rep8.ai_request_count == 0
    finally:
        server.stop()
