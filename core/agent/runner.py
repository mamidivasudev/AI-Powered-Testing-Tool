"""Unified runner facade for AI, Replay, and Auto (replay-with-AI-fallback) execution (Section 7)."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable, Literal
from uuid import uuid4

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.approvals.intervention import InterventionOutcome, InterventionRequest
from core.models import (
    ApprovalDecision,
    ApprovalRequest,
    ExecutionReport,
    ExecutionStatus,
)
from core.replay.engine import ReplayEngine
from database.models.entities import TestCaseRow
from database.repositories.db import DatabaseManager
from services.datasets.service import DatasetService
from services.recordings.service import RecordingService


def run_test_case(
    test_case: TestCaseRow,
    mode: Literal["auto", "ai", "replay"] = "auto",
    db: DatabaseManager | None = None,
    settings: AppSettings | None = None,
    orchestrator: AgentOrchestrator | None = None,
    url_override: str = "",
    secrets: dict[str, str] | None = None,
    dataset_row: dict[str, Any] | None = None,
    stop_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
    approval_callback: Callable[[ApprovalRequest], ApprovalDecision] | None = None,
    intervention_callback: Callable[[InterventionRequest], InterventionOutcome] | None = None,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
    log_callback: Callable[[str], None] | None = None,
    save_recording: bool = True,
) -> ExecutionReport:
    """Execute a TestCaseRow in 'auto', 'ai', or 'replay' mode."""
    cfg = settings or (orchestrator.settings if orchestrator is not None else AppSettings())
    orch = orchestrator or AgentOrchestrator(settings=cfg, log_callback=log_callback)

    render = (lambda t: DatasetService.render_template(t, dataset_row)) if dataset_row is not None else (lambda t: t)
    target_url = render(url_override or test_case.url)
    instruction = render(test_case.instruction)
    row_expected = DatasetService.extract_row_expected(dataset_row) if dataset_row is not None else []
    expected = row_expected or [e.strip() for e in render(test_case.expected_results).split("|") if e.strip()]

    rec_svc = RecordingService(db) if db is not None else None
    active_rec = rec_svc.get_active(test_case.id) if rec_svc is not None else None

    use_replay = (mode == "replay") or (mode == "auto" and active_rec is not None)
    if mode == "replay" and active_rec is None:
        return ExecutionReport(
            run_id=uuid4().hex[:12],
            objective=instruction,
            url=target_url,
            status=ExecutionStatus.INCOMPLETE,
            mode="replay",
            started_at=datetime.now().isoformat(timespec="seconds"),
            ended_at=datetime.now().isoformat(timespec="seconds"),
            summary="No active recording found for this test case.",
        )

    if use_replay and active_rec is not None:
        replay_engine = ReplayEngine(settings=cfg, log_callback=log_callback)
        # Strict Replay Only: never invoke LLM / AI fallback when mode == "replay".
        fallback = orch if (mode == "auto" and cfg.execution.allow_ai_fallback) else None
        rep = replay_engine.run(
            recording=active_rec,
            url=target_url,
            secrets=secrets,
            dataset_row=dataset_row,
            expected_results=expected,
            objective=instruction,
            stop_event=stop_event,
            pause_event=pause_event,
            approval_callback=approval_callback,
            intervention_callback=intervention_callback,
            event_callback=event_callback,
            fallback_orchestrator=fallback,
        )
        if rec_svc is not None and active_rec.id is not None:
            rec_svc.record_result(
                active_rec.id,
                passed=(rep.status == ExecutionStatus.PASS),
                status=rep.status.value,
                needs_update=True if rep.healed_steps else None,
            )
            if rep.mode == "hybrid" and rep.status == ExecutionStatus.PASS and rep.recording is not None and save_recording:
                saved = rec_svc.save(test_case.id, rep.recording, make_active=True)
                rep.recording = saved
                rep.recording_id = saved.id
        return rep

    rep = orch.run(
        url=target_url,
        objective=instruction,
        expected_results=expected,
        secrets=secrets,
        stop_event=stop_event,
        pause_event=pause_event,
        approval_callback=approval_callback,
        intervention_callback=intervention_callback,
        event_callback=event_callback,
        dataset_row=dataset_row,
        test_case_id=test_case.id,
    )
    if (
        rep.status == ExecutionStatus.PASS
        and rep.recording is not None
        and rec_svc is not None
        and save_recording
        and cfg.execution.auto_save_recording_on_pass
    ):
        saved = rec_svc.save(test_case.id, rep.recording, make_active=True)
        rep.recording = saved
        rep.recording_id = saved.id
    return rep
