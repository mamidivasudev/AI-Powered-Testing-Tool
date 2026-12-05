"""API Testing Adapter with SafetyPolicyEngine and deterministic assertions (Milestone 7)."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any
from uuid import uuid4

import httpx

from config.settings import AppSettings
from core.models import AssertionOutcome, ExecutionReport, ExecutionStatus, ExecutionStepRecord
from core.safety.policy import SafetyPolicyEngine


class APITestAdapter:
    """Executes HTTP API requests with safety validation and deterministic assertions."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self.settings = settings or AppSettings()

    def execute_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        form_data: dict[str, Any] | None = None,
        expected_status: int | None = 200,
        expected_json_fields: dict[str, Any] | None = None,
        body_contains: str = "",
        max_response_ms: float | None = None,
        allow_destructive: bool = False,
    ) -> ExecutionReport:
        run_id = uuid4().hex[:12]
        started = datetime.now().isoformat(timespec="seconds")
        cfg = self.settings.execution.model_copy()
        if allow_destructive:
            cfg.allow_destructive = True
            if method.upper() not in cfg.allowed_methods:
                cfg.allowed_methods.append(method.upper())
        safety = SafetyPolicyEngine(cfg)
        safety.pin_target(url)

        dec = safety.validate_network_request(url, method.upper(), is_navigation=False)
        if not dec.allowed:
            return ExecutionReport(
                run_id=run_id,
                objective=f"API {method.upper()} {url}",
                url=url,
                status=ExecutionStatus.BLOCKED,
                mode="replay",
                started_at=started,
                ended_at=datetime.now().isoformat(timespec="seconds"),
                safety_events=[dec.reason],
                summary=f"BLOCKED: {dec.reason}",
            )

        t0 = time.monotonic()
        try:
            with httpx.Client(timeout=self.settings.ollama.request_timeout_sec) as client:
                resp = client.request(
                    method=method.upper(),
                    url=url,
                    headers=headers,
                    params=params,
                    json=json_body,
                    data=form_data,
                )
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        except Exception as exc:  # noqa: BLE001
            return ExecutionReport(
                run_id=run_id,
                objective=f"API {method.upper()} {url}",
                url=url,
                status=ExecutionStatus.ERROR,
                mode="replay",
                started_at=started,
                ended_at=datetime.now().isoformat(timespec="seconds"),
                summary=f"API request error: {exc}",
            )

        outcomes: list[AssertionOutcome] = []
        if expected_status is not None:
            outcomes.append(
                AssertionOutcome(
                    assertion_id="API_STATUS",
                    passed=(resp.status_code == expected_status),
                    expected_value=str(expected_status),
                    actual_value=str(resp.status_code),
                    evidence=f"HTTP {method.upper()} {url} returned {resp.status_code} in {elapsed_ms}ms",
                )
            )
        if body_contains:
            outcomes.append(
                AssertionOutcome(
                    assertion_id="API_BODY_CONTAINS",
                    passed=(body_contains in resp.text),
                    expected_value=body_contains,
                    actual_value=resp.text[:250],
                    evidence="Checked response text substring",
                )
            )
        if expected_json_fields:
            try:
                data = resp.json()
            except Exception:  # noqa: BLE001
                data = {}
            for k, v in expected_json_fields.items():
                actual_v = data.get(k) if isinstance(data, dict) else None
                outcomes.append(
                    AssertionOutcome(
                        assertion_id=f"API_JSON_{k}",
                        passed=(actual_v == v),
                        expected_value=str(v),
                        actual_value=str(actual_v),
                        evidence=f"JSON field '{k}'",
                    )
                )
        if max_response_ms is not None:
            outcomes.append(
                AssertionOutcome(
                    assertion_id="API_LATENCY",
                    passed=(elapsed_ms <= max_response_ms),
                    expected_value=f"<= {max_response_ms}ms",
                    actual_value=f"{elapsed_ms}ms",
                    evidence="Response latency check",
                )
            )

        all_ok = bool(outcomes) and all(o.passed for o in outcomes)
        status = (
            ExecutionStatus.PASS
            if all_ok
            else (ExecutionStatus.INCOMPLETE if not outcomes else ExecutionStatus.FAIL)
        )
        return ExecutionReport(
            run_id=run_id,
            objective=f"API {method.upper()} {url}",
            url=url,
            status=status,
            mode="replay",
            started_at=started,
            ended_at=datetime.now().isoformat(timespec="seconds"),
            duration_seconds=round(elapsed_ms / 1000.0, 3),
            total_actions=1,
            assertions=outcomes,
            steps=[
                ExecutionStepRecord(
                    step_number=1,
                    phase="API",
                    tool_name=f"api_{method.lower()}",
                    result_summary=f"{method.upper()} {url} -> {resp.status_code} ({elapsed_ms}ms)",
                    status="OK" if all_ok else "FAIL",
                    source="replay",
                    url=url,
                )
            ],
            summary=f"API {method.upper()} completed with HTTP {resp.status_code}",
        )
