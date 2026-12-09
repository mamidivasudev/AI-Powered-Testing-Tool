"""Deterministic ReplayEngine with SafetyPolicyEngine, SelfHealer, and AI fallback (Section 6)."""

from __future__ import annotations

import difflib
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from ai.analysis.failure_analyzer import FailureAnalyzer
from ai.analysis.self_healer import SelfHealer
from config.settings import AppSettings, REPORTS_DIR, SCREENSHOTS_DIR, TRACES_DIR
from core.approvals.intervention import (
    HumanInterventionManager,
    InterventionOutcome,
    InterventionRequest,
    InterventionType,
)
from core.approvals.manager import ApprovalManager
from core.assertions.engine import AssertionEngine
from core.browser.engine import BrowserEngine
from core.execution.loop_detector import LoopDetector
from core.models import (
    ApprovalDecision,
    ApprovalRequest,
    AssertionOutcome,
    AssertionSpec,
    AssertionType,
    ExecutionReport,
    ExecutionStatus,
    ExecutionStepRecord,
    Goal,
    GoalStatus,
    ObservedElement,
    PageObservation,
    RecordedStep,
    Recording,
    ToolCallRequest,
)
from core.observation.challenge_detector import ChallengeDetector
from core.observation.dom_observer import DOMObserver
from core.planner.planner import _spec_from_expected
from core.safety.policy import SafetyPolicyEngine
from reporting.comparison import classify_failure
from services.datasets.service import DatasetService
from services.recordings.service import validate_recording_secret_free


_NEGATIVE_TYPES = frozenset(
    {
        AssertionType.TEXT_NOT_CONTAINS,
        AssertionType.TEXT_NOT_EQUALS,
        AssertionType.ELEMENT_ABSENT,
        AssertionType.ELEMENT_HIDDEN,
    }
)


def resolve_replay_assertions(
    recording: Recording,
    expected_results: list[str] | None = None,
    dataset_row: dict[str, Any] | None = None,
    prefer_expected_results: bool = True,
) -> tuple[list[AssertionSpec], list[str]]:
    """Resolve authoritative assertions for replay, preventing silent overrides."""
    notes: list[str] = []
    step_specs: list[AssertionSpec] = []
    rec_final_specs: list[AssertionSpec] = []

    for sp in recording.assertions:
        if not sp.enabled:
            continue
        sp_copy = sp.model_copy(deep=True)
        if dataset_row:
            sp_copy.expected_value = DatasetService.render_template(sp_copy.expected_value, dataset_row)
        if sp_copy.step_id is not None or sp_copy.step_index is not None:
            step_specs.append(sp_copy)
        else:
            rec_final_specs.append(sp_copy)

    exp_specs: list[AssertionSpec] = []
    for i, exp in enumerate(expected_results or [], start=1):
        cleaned = exp.strip()
        if not cleaned:
            continue
        if dataset_row:
            cleaned = DatasetService.render_template(cleaned, dataset_row)
        exp_specs.append(_spec_from_expected(f"A{i}", cleaned))

    if exp_specs:
        if not rec_final_specs:
            final_specs = exp_specs
        elif prefer_expected_results:
            rec_sig = [(s.assertion_type, s.expected_value) for s in rec_final_specs]
            exp_sig = [(s.assertion_type, s.expected_value) for s in exp_specs]
            if rec_sig != exp_sig:
                notes.append("Updated expected_results applied over stored recording assertions.")
                final_specs = exp_specs
            else:
                final_specs = rec_final_specs
        else:
            final_specs = rec_final_specs
    else:
        final_specs = rec_final_specs

    return step_specs + final_specs, notes


_PLACEHOLDER_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def render_step_value(
    template: str,
    secrets: dict[str, str],
    dataset_row: dict[str, Any] | None = None,
) -> str:
    """Render {{PLACEHOLDERS}} from dataset_row and secrets without leaking defaults."""
    out = template
    if dataset_row:
        out = DatasetService.render_template(out, dataset_row)
    for k, v in secrets.items():
        out = out.replace(f"{{{{{k}}}}}", v)
    return out


def fingerprint_matches(expected_fp: dict[str, Any], live_info: dict[str, Any]) -> bool:
    """Verify live element matches recorded tag, role/input_type, and >= 0.6 name similarity."""
    if not expected_fp:
        return True
    exp_tag = str(expected_fp.get("tag", "")).lower()
    live_tag = str(live_info.get("tag", "")).lower()
    if exp_tag and live_tag and exp_tag != live_tag:
        # Allow label <-> input swap only if neither is button/a
        if not ({exp_tag, live_tag} <= {"label", "input"}):
            return False

    exp_type = str(expected_fp.get("input_type", "")).lower()
    live_type = str(live_info.get("input_type", "")).lower()
    if exp_type and live_type and exp_type != live_type:
        return False

    # Combobox / <select> visible text reflects the currently selected option, which can differ across runs.
    exp_role = str(expected_fp.get("role", "")).lower()
    live_role = str(live_info.get("role", "")).lower()
    if exp_tag == "select" or exp_role == "combobox":
        if exp_role and live_role and exp_role != live_role:
            return False
        exp_lbl = str(expected_fp.get("label", "")).strip().lower()
        live_lbl = str(live_info.get("label", "")).strip().lower()
        if exp_lbl and live_lbl:
            return (
                exp_lbl in live_lbl
                or live_lbl in exp_lbl
                or difflib.SequenceMatcher(None, exp_lbl, live_lbl).ratio() >= 0.6
            )
        return True

    exp_name = (
        expected_fp.get("accessible_name")
        or expected_fp.get("label")
        or expected_fp.get("placeholder")
        or expected_fp.get("text")
        or ""
    ).strip().lower()
    live_name = (
        live_info.get("accessible_name")
        or live_info.get("label")
        or live_info.get("placeholder")
        or live_info.get("text")
        or ""
    ).strip().lower()
    if exp_name and live_name:
        if exp_name in live_name or live_name in exp_name:
            return True
        ratio = difflib.SequenceMatcher(None, exp_name, live_name).ratio()
        return ratio >= 0.6
    return True


def _read_live_element_info(loc) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    """Read live DOM properties and attributes for safety and fingerprint checks."""
    return loc.evaluate(
        """(el) => {
          const tag = el.tagName.toLowerCase();
          const inputType = (el.getAttribute('type') || '').toLowerCase();
          let label = '';
          if (el.id) {
            const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
            if (lbl) label = lbl.innerText.trim();
          }
          if (!label && el.closest('label')) label = el.closest('label').innerText.trim();
          const ariaLabel = el.getAttribute('aria-label') || '';
          const text = (el.innerText || '').trim().slice(0, 120);
          const placeholder = el.getAttribute('placeholder') || '';
          const role = el.getAttribute('role') || (tag === 'button' ? 'button' : (tag === 'a' ? 'link' : ''));
          const attrs = {};
          for (const k of ['id', 'name', 'data-testid', 'data-action', 'href', 'type', 'class']) {
            const v = el.getAttribute(k);
            if (v) attrs[k] = v.slice(0, 120);
          }
          const form = el.closest('form');
          if (form && form.getAttribute('action')) {
            attrs['form-action'] = form.getAttribute('action').slice(0, 120);
          }
          return {
            tag,
            role,
            input_type: inputType,
            label,
            placeholder,
            text,
            accessible_name: (ariaLabel || label || text || placeholder).slice(0, 120),
            enabled: !el.disabled,
            attributes: attrs
          };
        }"""
    )


class ReplayEngine:
    """Replays a saved Recording deterministically without calling the LLM."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        log_callback: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = settings or AppSettings()
        self.settings.ensure_storage_dirs()
        self.log_callback = log_callback or (lambda _: None)
        self.observer = DOMObserver()
        self.assertions = AssertionEngine()
        self.challenge_detector = ChallengeDetector()
        self.healer = SelfHealer()

    def _log(self, msg: str, secrets: dict[str, str]) -> None:
        self.log_callback(str(SafetyPolicyEngine.mask_secrets(msg, secrets)))

    def _locate_step_element(
        self,
        step: RecordedStep,
        browser: BrowserEngine,
        timeout_sec: float,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Try recorded locators in order; require unique visible element + fingerprint match."""
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() <= deadline:
            for rec_loc in step.locators:
                try:
                    loc = browser.active_target.locator(rec_loc.value)
                    if loc.count() != 1:
                        continue
                    if not loc.is_visible():
                        continue
                    info = _read_live_element_info(loc)
                    if fingerprint_matches(step.element_fingerprint, info):
                        return rec_loc.value, info
                except Exception:  # noqa: BLE001
                    continue
            time.sleep(0.15)
        return None, None

    @staticmethod
    def _step_delay(
        delay: float,
        stop_event: threading.Event,
        pause_event: threading.Event,
        loop_detector: LoopDetector,
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        """Inter-step delay that honours Pause/Stop immediately and never bills paused time to the run budget."""
        end = time.monotonic() + delay
        while not stop_event.is_set():
            if pause_event.is_set():
                emit({"type": "status", "text": "Replay paused..."})
                paused_at = time.monotonic()
                while pause_event.is_set() and not stop_event.is_set():
                    stop_event.wait(0.1)
                loop_detector.exclude_time(time.monotonic() - paused_at)
                return  # the pause already satisfied the delay
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            stop_event.wait(min(0.1, remaining))

    def _apply_wait(self, step: RecordedStep, browser: BrowserEngine) -> None:
        if step.wait_after == "none":
            return
        if step.wait_after == "text" and step.wait_text:
            try:
                browser.wait_for_text(step.wait_text, timeout_ms=int(self.settings.execution.replay_step_timeout_sec * 1000))
            except Exception:  # noqa: BLE001
                pass
            return
        if step.wait_after == "network_idle":
            try:
                browser.page.wait_for_load_state("networkidle", timeout=3000)
            except Exception:  # noqa: BLE001
                pass

    def _execute_browser_action(
        self,
        action: str,
        locator_str: str | None,
        rendered_val: str,
        browser: BrowserEngine,
        runtime_vars: dict[str, str] | None = None,
        variable_name: str = "",
        run_id: str = "replay",
        screenshots: list[str] | None = None,
    ) -> None:
        if action == "navigate":
            browser.navigate(rendered_val)
        elif action == "click":
            assert locator_str is not None
            browser.click(locator_str)
        elif action == "double_click":
            assert locator_str is not None
            browser.double_click(locator_str)
        elif action == "right_click":
            assert locator_str is not None
            browser.right_click(locator_str)
        elif action == "fill":
            assert locator_str is not None
            browser.fill(locator_str, rendered_val)
        elif action == "clear_input":
            assert locator_str is not None
            browser.clear_input(locator_str)
        elif action == "select_option":
            assert locator_str is not None
            browser.select_option(locator_str, rendered_val)
        elif action == "check":
            assert locator_str is not None
            browser.check(locator_str)
        elif action == "uncheck":
            assert locator_str is not None
            browser.uncheck(locator_str)
        elif action == "press_key":
            browser.press_key(rendered_val or "Enter")
        elif action == "hover":
            assert locator_str is not None
            browser.hover(locator_str)
        elif action == "scroll":
            direction, amount = "down", 400
            if ":" in rendered_val:
                d, _, a = rendered_val.partition(":")
                direction = d.strip() or "down"
                if a.strip().isdigit():
                    amount = int(a.strip())
            elif rendered_val.strip().isdigit():
                amount = int(rendered_val.strip())
            if locator_str:
                try:
                    signed = amount if direction == "down" else -amount
                    loc = browser.active_target.locator(locator_str).first
                    loc.evaluate("(el, d) => { el.scrollTop = (el.scrollTop || 0) + d; }", signed)
                    return
                except Exception:  # noqa: BLE001
                    pass
            browser.scroll(direction, amount)
        elif action == "wait_for_element":
            assert locator_str is not None
            browser.wait_for_element(locator_str)
        elif action == "wait_for_text":
            browser.wait_for_text(rendered_val)
        elif action == "wait_for_url":
            browser.wait_for_url(rendered_val)
        elif action == "switch_tab":
            browser.switch_tab(int(rendered_val or "0"), wait_ms=int(self.settings.execution.replay_step_timeout_sec * 1000))
        elif action == "switch_frame":
            browser.switch_frame(rendered_val or "main")
        elif action == "take_screenshot":
            shot = browser.screenshot(SCREENSHOTS_DIR / f"{run_id}_checkpoint_{len(screenshots or []) + 1}.png")
            if shot and screenshots is not None:
                screenshots.append(shot)
        elif action == "extract_value":
            assert locator_str is not None
            extracted = browser.read_text(locator_str)
            if runtime_vars is not None and variable_name:
                runtime_vars[variable_name] = extracted
        elif action == "set_variable":
            if runtime_vars is not None and variable_name:
                runtime_vars[variable_name] = rendered_val
        else:
            raise ValueError(f"Unsupported replay action: {action}")

    def run(
        self,
        recording: Recording,
        url: str,
        secrets: dict[str, str] | None = None,
        dataset_row: dict[str, Any] | None = None,
        expected_results: list[str] | None = None,
        objective: str = "",
        stop_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        approval_callback: Callable[[ApprovalRequest], ApprovalDecision] | None = None,
        intervention_callback: Callable[[InterventionRequest], InterventionOutcome] | None = None,
        event_callback: Callable[[dict[str, Any]], None] | None = None,
        fallback_orchestrator: Any = None,
        prefer_expected_results: bool = True,
    ) -> ExecutionReport:
        run_id = uuid4().hex[:12]
        started_at = datetime.now().isoformat(timespec="seconds")
        secrets = secrets or {}
        stop_event = stop_event or threading.Event()
        pause_event = pause_event or threading.Event()
        emit = event_callback or (lambda _: None)

        safety = SafetyPolicyEngine(self.settings.execution)
        safety.pin_target(url)
        loop_detector = LoopDetector(self.settings.execution)

        def _timed(cb):  # type: ignore[no-untyped-def]
            if cb is None:
                return None

            def wrapper(req):  # type: ignore[no-untyped-def]
                t0 = time.monotonic()
                try:
                    return cb(req)
                finally:
                    loop_detector.exclude_time(time.monotonic() - t0)

            return wrapper

        approvals = ApprovalManager(_timed(approval_callback))
        interventions = HumanInterventionManager(callback=_timed(intervention_callback))

        steps_log: list[ExecutionStepRecord] = []
        assertion_outcomes: list[AssertionOutcome] = []
        screenshots: list[str] = []
        replay_notes: list[str] = []
        healed_steps: list[int] = []
        goals: list[Goal] = []

        # Resolve authoritative assertions (step-bound + final) without silently ignoring updates
        specs, resolution_notes = resolve_replay_assertions(
            recording=recording,
            expected_results=expected_results,
            dataset_row=dataset_row,
            prefer_expected_results=prefer_expected_results,
        )
        replay_notes.extend(resolution_notes)
        for idx, sp in enumerate(specs, start=1):
            goals.append(
                Goal(
                    goal_id=f"G{idx}",
                    description=f"Verify {sp.assertion_type.value}: {sp.expected_value}",
                    expected_result=sp.expected_value,
                    assertion=sp,
                )
            )
        step_goals = [g for g in goals if g.assertion and (g.assertion.step_id is not None or g.assertion.step_index is not None)]
        final_goals = [g for g in goals if g.assertion and g.assertion.step_id is None and g.assertion.step_index is None]
        any_assertion_failed = False

        browser: BrowserEngine | None = None
        final_status: dict[str, Any] = {"status": None, "trace": ""}
        mode: str = "replay"
        replay_status = "ok"
        ai_requests = 0
        out_recording: Recording | None = None

        def build_report(status: ExecutionStatus, summary: str) -> ExecutionReport:
            final_status["status"] = status
            trace_file = ""
            if browser is not None and self.settings.execution.record_trace and status != ExecutionStatus.PASS:
                trace_file = str(TRACES_DIR / f"{run_id}.zip")
            final_status["trace"] = trace_file
            rep = ExecutionReport(
                run_id=run_id,
                test_case_id=recording.test_case_id,
                recording_version=recording.version,
                browser=self.settings.execution.browser_type,
                masked_test_data=DatasetService.mask_sensitive_row(dataset_row) if dataset_row else {},
                objective=objective or f"Replay recording v{recording.version}",
                url=url,
                status=status,
                mode=mode,  # type: ignore[arg-type]
                recording_id=recording.id,
                recording=out_recording,
                replay_status=replay_status,
                replay_notes=replay_notes,
                healed_steps=healed_steps,
                started_at=started_at,
                ended_at=datetime.now().isoformat(timespec="seconds"),
                duration_seconds=round(loop_detector.elapsed_seconds(), 2),
                total_actions=len(steps_log),
                ai_request_count=ai_requests,
                goals=goals,
                assertions=assertion_outcomes,
                steps=steps_log,
                safety_events=safety.safety_events,
                intervention_events=[e.model_dump() for e in interventions.events],
                console_errors=[SafetyPolicyEngine.mask_secrets(c, secrets) for c in browser.console_errors]
                if browser
                else [],
                failed_requests=[
                    SafetyPolicyEngine.mask_secrets(r, secrets)
                    for r in (*browser.failed_requests, *browser.http_errors)
                ]
                if browser
                else [],
                dialogs=list(browser.dialogs) if browser else [],
                screenshots=[s for s in screenshots if s],
                trace_path=trace_file,
                summary=summary,
            )
            rep.failure_category = classify_failure(rep)
            if status in (ExecutionStatus.FAIL, ExecutionStatus.ERROR, ExecutionStatus.INCOMPLETE):
                try:
                    rep.failure_analysis = FailureAnalyzer().analyze(rep, use_ai=False).model_dump()
                except Exception:  # noqa: BLE001
                    pass
            REPORTS_DIR.mkdir(parents=True, exist_ok=True)
            (REPORTS_DIR / f"report_{run_id}.json").write_text(
                rep.model_dump_json(indent=2), encoding="utf-8"
            )
            return rep

        # Validate secret-free recording before touching the browser
        try:
            validate_recording_secret_free(recording)
        except ValueError as exc:
            safety.safety_events.append(f"BLOCKED: {exc}")
            return build_report(ExecutionStatus.BLOCKED, str(exc))

        url_check = safety.validate_url(url)
        if not url_check.allowed:
            return build_report(ExecutionStatus.BLOCKED, url_check.reason)

        browser = BrowserEngine(
            config=self.settings.execution,
            request_validator=lambda req_url, method, is_nav: safety.validate_network_request(
                req_url, method, is_nav
            ).allowed,
        )

        try:
            browser.start()
            self._log(f"[REPLAY] Browser started. Navigating to {url}", secrets)
            emit({"type": "timeline", "text": "Replay browser launched", "status": "done"})
            browser.navigate(url)

            initial_obs = self.observer.observe(browser.active_target, browser.console_errors, browser.failed_requests)
            initial_fp = initial_obs.fingerprint
            baseline_ids: set[str] = set()
            for g in final_goals:
                if g.assertion and g.assertion.assertion_type not in _NEGATIVE_TYPES:
                    if self.assertions.evaluate(g.assertion, browser, initial_obs).passed:
                        baseline_ids.add(g.goal_id)

            action_performed = False
            needs_update = False
            resolved_challenges: set[str] = set()
            runtime_vars: dict[str, str] = {}
            prev_step: RecordedStep | None = None

            for step in recording.steps:
                if not step.enabled:
                    continue
                if pause_event.is_set() and not stop_event.is_set():
                    emit({"type": "status", "text": "Replay paused..."})
                    paused_at = time.monotonic()
                    while pause_event.is_set() and not stop_event.is_set():
                        time.sleep(0.2)
                    loop_detector.exclude_time(time.monotonic() - paused_at)

                if stop_event.is_set():
                    return build_report(ExecutionStatus.CANCELLED, "Cancelled by user")

                if limit_reason := loop_detector.check_limits(len(steps_log)):
                    return build_report(ExecutionStatus.INCOMPLETE, limit_reason)

                challenge = self.challenge_detector.detect(browser.page)
                challenge_key = f"{challenge.challenge_type}:{browser.page.url}"
                if challenge.detected and challenge_key not in resolved_challenges:
                    itype = (
                        InterventionType.OTP_MFA
                        if challenge.challenge_type == "otp_mfa"
                        else InterventionType.CAPTCHA
                    )
                    outcome = interventions.request_intervention(
                        intervention_type=itype,
                        reason=challenge.details,
                        url=browser.page.url,
                    )
                    if outcome != InterventionOutcome.COMPLETED:
                        return build_report(ExecutionStatus.BLOCKED, f"Intervention {outcome.value}: {challenge.details}")
                    resolved_challenges.add(challenge_key)

                rendered_val = render_step_value(step.value, secrets, dataset_row)
                for vk, vv in runtime_vars.items():
                    rendered_val = rendered_val.replace(f"{{{{{vk}}}}}", vv)
                if step.action == "navigate":
                    nav_decision = safety.validate_url(rendered_val)
                    if not nav_decision.allowed:
                        return build_report(ExecutionStatus.BLOCKED, nav_decision.reason)
                    self._execute_browser_action("navigate", None, rendered_val, browser)
                    action_performed = True
                    rec = ExecutionStepRecord(
                        step_number=len(steps_log) + 1,
                        phase="REPLAY",
                        tool_name="navigate",
                        arguments={"url": SafetyPolicyEngine.mask_secrets(rendered_val, secrets)},
                        result_summary=f"Navigated to {browser.page.url}",
                        status="OK",
                        source="replay",
                        url=browser.page.url,
                    )
                    steps_log.append(rec)
                    prev_step = None
                    continue

                if step.action in (
                    "press_key",
                    "wait_for_text",
                    "wait_for_url",
                    "scroll",
                    "switch_tab",
                    "switch_frame",
                    "take_screenshot",
                    "set_variable",
                ):
                    if step.action == "press_key":
                        obs_now = self.observer.observe(browser.active_target)
                        key_dec = safety.validate_key_press(rendered_val or "Enter", obs_now)
                        if not key_dec.allowed:
                            return build_report(ExecutionStatus.BLOCKED, key_dec.reason)
                    self._execute_browser_action(
                        step.action,
                        step.locators[0].value if (step.action == "scroll" and step.locators) else None,
                        rendered_val,
                        browser,
                        runtime_vars=runtime_vars,
                        variable_name=step.variable_name,
                        run_id=run_id,
                        screenshots=screenshots,
                    )
                    if step.action not in ("wait_for_text", "wait_for_url", "take_screenshot", "set_variable"):
                        action_performed = True
                    steps_log.append(
                        ExecutionStepRecord(
                            step_number=len(steps_log) + 1,
                            phase="REPLAY",
                            tool_name=step.action,
                            arguments={"value": SafetyPolicyEngine.mask_secrets(rendered_val, secrets)},
                            result_summary=f"Executed {step.action}",
                            status="OK",
                            source="replay",
                            url=browser.page.url,
                        )
                    )
                    prev_step = None
                    continue

                # Skip duplicate check/uncheck on hidden <input> immediately after clicking its <label> toggle
                if (
                    step.action in ("check", "uncheck")
                    and prev_step is not None
                    and prev_step.action == "click"
                    and prev_step.element_fingerprint.get("tag") == "label"
                    and any(
                        c.value.startswith(p.value)
                        for p in prev_step.locators
                        for c in step.locators
                    )
                ):
                    prev_step = step
                    continue

                # Element-targeted step
                locator_str, live_info = self._locate_step_element(
                    step, browser, self.settings.execution.replay_step_timeout_sec
                )
                step_source: str = "replay"

                if locator_str is None or live_info is None:
                    # Try deterministic SelfHealer first
                    obs_now = self.observer.observe(browser.active_target)
                    target_hint = (
                        step.element_fingerprint.get("accessible_name")
                        or step.element_fingerprint.get("label")
                        or step.element_fingerprint.get("text")
                        or step.element_fingerprint.get("placeholder")
                        or ""
                    )
                    suggestion = (
                        self.healer.suggest(
                            target_hint,
                            obs_now,
                            preferred_tag=step.element_fingerprint.get("tag") or None,
                        )
                        if target_hint
                        else None
                    )
                    if suggestion and suggestion.confidence >= self.settings.execution.heal_min_confidence:
                        healed_el = next(
                            (e for e in obs_now.elements if e.ref == suggestion.suggested_ref),
                            None,
                        )
                        if healed_el is not None:
                            unique_loc = next(
                                (
                                    cand
                                    for cand in healed_el.candidate_locators
                                    if browser.active_target.locator(cand).count() == 1
                                ),
                                None,
                            )
                            if unique_loc is None:
                                healed_el = None
                        if healed_el is not None and unique_loc is not None:
                            heal_req = ToolCallRequest(
                                tool_name=step.action,
                                arguments={"element_ref": healed_el.ref, "value": rendered_val},
                            )
                            heal_dec = safety.validate_tool_call(heal_req, obs_now)
                            if not heal_dec.allowed:
                                return build_report(ExecutionStatus.BLOCKED, heal_dec.reason)
                            locator_str = unique_loc
                            live_info = {
                                "tag": healed_el.tag,
                                "role": healed_el.role,
                                "input_type": healed_el.input_type,
                                "label": healed_el.label,
                                "placeholder": healed_el.placeholder,
                                "text": healed_el.text,
                                "accessible_name": healed_el.accessible_name,
                                "attributes": healed_el.attributes,
                            }
                            step_source = "healed"
                            needs_update = True
                            healed_steps.append(step.index)
                            note = f"healed step {step.index} -> {locator_str} (conf={suggestion.confidence})"
                            replay_notes.append(note)
                            self._log(note, secrets)

                if locator_str is None or live_info is None:
                    # Fallback to AI orchestrator if available and permitted
                    if fallback_orchestrator is not None and self.settings.execution.allow_ai_fallback:
                        mode = "hybrid"
                        replay_status = "healed_by_ai"
                        replay_notes.append(f"Step {step.index} ({step.action}) failed; handed over to AI.")
                        self._log(f"Replay fallback to AI at step {step.index}", secrets)
                        prior_hist = [
                            {"step": s.step_number, "tool": s.tool_name, "result": s.result_summary}
                            for s in steps_log
                        ]
                        ai_rep = fallback_orchestrator.run(
                            url=browser.page.url,
                            objective=objective or f"Continue after step {step.index - 1}",
                            expected_results=[g.expected_result for g in goals if g.expected_result],
                            secrets=secrets,
                            stop_event=stop_event,
                            pause_event=pause_event,
                            approval_callback=approval_callback,
                            intervention_callback=intervention_callback,
                            event_callback=event_callback,
                            dataset_row=dataset_row,
                            test_case_id=recording.test_case_id,
                            initial_browser=browser,
                            prior_history=prior_hist,
                        )
                        ai_requests += ai_rep.ai_request_count
                        steps_log.extend(ai_rep.steps)
                        assertion_outcomes.extend(ai_rep.assertions)
                        screenshots.extend(ai_rep.screenshots)
                        if ai_rep.status == ExecutionStatus.PASS and ai_rep.recording is not None:
                            new_rec = ai_rep.recording.model_copy(deep=True)
                            new_rec.version = (recording.version or 1) + 1
                            out_recording = new_rec
                        return build_report(ai_rep.status, f"Hybrid fallback: {ai_rep.summary}")

                    return build_report(
                        ExecutionStatus.INCOMPLETE,
                        f"Replay step {step.index} ({step.action}) element not found.",
                    )

                # Safety validation on the live element
                synth_el = ObservedElement(
                    ref="r1",
                    tag=str(live_info.get("tag", "")),
                    role=str(live_info.get("role", "")),
                    accessible_name=str(live_info.get("accessible_name", "")),
                    label=str(live_info.get("label", "")),
                    placeholder=str(live_info.get("placeholder", "")),
                    input_type=str(live_info.get("input_type", "")),
                    text=str(live_info.get("text", "")),
                    attributes=dict(live_info.get("attributes", {})),
                    candidate_locators=[locator_str],
                )
                synth_obs = PageObservation(url=browser.page.url, elements=[synth_el])
                req = ToolCallRequest(
                    tool_name=step.action,
                    arguments={"element_ref": "r1", "value": rendered_val},
                )
                decision = safety.validate_tool_call(req, synth_obs)
                if not decision.allowed:
                    return build_report(ExecutionStatus.BLOCKED, decision.reason)
                if decision.requires_approval or (
                    step.sensitive and self.settings.execution.require_approval_for_sensitive
                ):
                    appr = approvals.request_approval(
                        proposed_action=f"{step.action} {locator_str}",
                        target_application=browser.page.url,
                        target_element_or_endpoint=locator_str,
                        expected_effect="Execute recorded sensitive step",
                        reason_for_action="Replay of recorded step",
                        potential_risk=decision.risk_reason or "State-changing action",
                    )
                    if appr == ApprovalDecision.REJECT:
                        return build_report(ExecutionStatus.BLOCKED, "REJECTED by human reviewer")
                    if appr == ApprovalDecision.STOP:
                        return build_report(ExecutionStatus.CANCELLED, "STOPPED by human reviewer")

                self._execute_browser_action(
                    step.action,
                    locator_str,
                    rendered_val,
                    browser,
                    runtime_vars=runtime_vars,
                    variable_name=step.variable_name,
                    run_id=run_id,
                    screenshots=screenshots,
                )
                self._apply_wait(step, browser)
                action_performed = True

                display_val = (
                    "***"
                    if synth_el.input_type == "password"
                    else SafetyPolicyEngine.mask_secrets(rendered_val, secrets)
                )
                rec = ExecutionStepRecord(
                    step_number=len(steps_log) + 1,
                    phase="HEALED" if step_source == "healed" else "REPLAY",
                    tool_name=step.action,
                    arguments={"locator": locator_str, "value": display_val} if display_val else {"locator": locator_str},
                    result_summary=f"[{step_source.upper()}] {step.action} {locator_str}",
                    status="OK",
                    source=step_source,  # type: ignore[arg-type]
                    url=browser.page.url,
                )
                steps_log.append(rec)
                self._log(f"Step {rec.step_number}: {rec.result_summary}", secrets)
                live_shot = browser.screenshot(SCREENSHOTS_DIR / f"{run_id}_live.png")
                if live_shot:
                    screenshots.append(live_shot)
                emit(
                    {
                        "type": "step",
                        "step_number": rec.step_number,
                        "label": rec.result_summary,
                        "actions": len(steps_log),
                        "passed_goals": sum(1 for g in goals if g.status == GoalStatus.COMPLETED),
                        "total_goals": len(goals),
                        "duration": round(loop_detector.elapsed_seconds(), 1),
                        "screenshot": live_shot,
                        "url": browser.page.url,
                    }
                )
                if self.settings.execution.replay_step_delay_sec > 0:
                    self._step_delay(
                        self.settings.execution.replay_step_delay_sec, stop_event, pause_event, loop_detector, emit
                    )
                prev_step = step

                # Step-level deterministic assertions bound to this step
                bound_goals = [
                    g
                    for g in step_goals
                    if g.assertion
                    and (
                        (g.assertion.step_id is not None and g.assertion.step_id == step.step_id)
                        or (g.assertion.step_id is None and g.assertion.step_index == step.index)
                    )
                ]
                if bound_goals:
                    step_obs = self.observer.observe(
                        browser.active_target, browser.console_errors, browser.failed_requests
                    )
                    for g in bound_goals:
                        assert g.assertion is not None
                        outcome = self.assertions.evaluate(g.assertion, browser, step_obs)
                        assertion_outcomes.append(outcome)
                        if outcome.passed:
                            g.status = GoalStatus.COMPLETED
                            g.actual_result = outcome.actual_value
                            g.assertion_status = "Passed"
                        else:
                            g.status = GoalStatus.FAILED
                            g.actual_result = outcome.actual_value
                            g.assertion_status = "Failed"
                            any_assertion_failed = True
                            if g.assertion.hard:
                                shot = browser.screenshot(SCREENSHOTS_DIR / f"{run_id}_fail.png")
                                if shot:
                                    screenshots.append(shot)
                                return build_report(
                                    ExecutionStatus.FAIL,
                                    f"Hard assertion {g.assertion.assertion_id} failed after step {step.index}: {outcome.evidence}",
                                )

            # Evaluate deterministic final assertions after replay completes
            post_obs = self.observer.observe(browser.active_target, browser.console_errors, browser.failed_requests)
            if not goals:
                return build_report(
                    ExecutionStatus.INCOMPLETE,
                    "Replay completed steps, but no assertions were defined to verify PASS.",
                )

            all_passed = not any_assertion_failed
            for g in final_goals:
                if g.assertion is None:
                    continue
                if g.goal_id in baseline_ids and post_obs.fingerprint == initial_fp:
                    all_passed = False
                    g.status = GoalStatus.FAILED
                    g.assertion_status = "Failed"
                    continue
                outcome = self.assertions.evaluate(g.assertion, browser, post_obs)
                assertion_outcomes.append(outcome)
                if outcome.passed:
                    g.status = GoalStatus.COMPLETED
                    g.actual_result = outcome.actual_value
                    g.assertion_status = "Passed"
                else:
                    g.status = GoalStatus.FAILED
                    g.actual_result = outcome.actual_value
                    g.assertion_status = "Failed"
                    all_passed = False

            if all_passed and action_performed:
                if needs_update:
                    replay_notes.append("Recording needs_update=True due to healed steps.")
                shot = browser.screenshot(SCREENSHOTS_DIR / f"{run_id}_pass.png")
                if shot:
                    screenshots.append(shot)
                return build_report(
                    ExecutionStatus.PASS,
                    "Replay completed and all deterministic assertions passed.",
                )

            shot = browser.screenshot(SCREENSHOTS_DIR / f"{run_id}_fail.png")
            if shot:
                screenshots.append(shot)
            return build_report(
                ExecutionStatus.FAIL,
                "Replay finished steps, but expected assertion(s) failed.",
            )

        except Exception as exc:  # noqa: BLE001
            self._log(f"REPLAY ERROR: {exc}", secrets)
            return build_report(ExecutionStatus.ERROR, f"Replay error: {exc}")
        finally:
            if browser is not None:
                keep_trace = final_status.get("status") not in (None, ExecutionStatus.PASS) and final_status.get("trace")
                browser.close(Path(final_status["trace"]) if keep_trace else None)
