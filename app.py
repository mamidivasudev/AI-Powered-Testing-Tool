"""RecordOnce AI — Entry Point (PySide6 Desktop UI + CLI Runner)."""

from __future__ import annotations

import argparse

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.recording.manual_recorder import ManualRecorder
from core.replay.engine import ReplayEngine
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService


def run_cli(args: argparse.Namespace) -> int:
    settings = AppSettings()  # picks up RECORDONCE_* environment variables / .env
    if args.ollama_url:
        settings.ollama.base_url = args.ollama_url
    if args.model:
        settings.ollama.text_model = args.model
    if args.headless:
        settings.execution.headless = True
    if args.allow_host:
        extra_hosts = [h.strip() for h in args.allow_host.split(",") if h.strip()]
        settings.execution.allowed_hosts = list(dict.fromkeys(settings.execution.allowed_hosts + extra_hosts))

    if args.record_url:
        recorder = ManualRecorder(settings=settings)
        recorder.start(args.record_url)
        print(f"Manual recorder started on {args.record_url}. Interact in browser, then press Enter to save...")
        try:
            while True:
                recorder.poll(200)
        except KeyboardInterrupt:
            pass
        rec = recorder.stop(expected_results=[e.strip() for e in args.expected.split("|") if e.strip()])
        db = DatabaseManager()
        tc = TestCaseService(db).create(
            name=f"Recorded {args.record_url[:40]}",
            instruction=args.objective,
            expected_results=args.expected,
            url=args.record_url,
        )
        saved = RecordingService(db).save(tc.id, rec, make_active=True)
        print(f"Saved Recording ID: {saved.id} (v{saved.version}, {len(saved.steps)} steps)")
        return 0

    server: HMSDemoServer | None = None
    target_url = args.url
    if args.demo or not target_url:
        args.username = args.username or "demo"
        args.password = args.password or "demo123"
        server = HMSDemoServer()
        target_url = server.start() + "/login"
        print(f"Started local HMS Demo Server at {target_url}")

    try:
        secrets = {}
        if args.username:
            secrets["TEST_USERNAME"] = args.username
        if args.password:
            secrets["TEST_PASSWORD"] = args.password

        if args.recording is not None:
            db = DatabaseManager()
            rec = RecordingService(db).get(args.recording)
            if rec is None:
                print(f"ERROR: Recording {args.recording} not found")
                return 1
            orch = AgentOrchestrator(settings=settings, log_callback=print) if args.mode != "replay" else None
            report = ReplayEngine(settings=settings, log_callback=print).run(
                recording=rec,
                url=target_url,
                secrets=secrets,
                expected_results=[e.strip() for e in args.expected.split("|") if e.strip()],
                objective=args.objective,
                fallback_orchestrator=orch,
            )
        else:
            orchestrator = AgentOrchestrator(settings=settings, log_callback=print)
            report = orchestrator.run(
                url=target_url,
                objective=args.objective,
                expected_results=[e.strip() for e in args.expected.split("|") if e.strip()],
                secrets=secrets,
            )
        print(f"\nFINAL STATUS: {report.status.value} (mode={report.mode})")
        print(f"SUMMARY: {report.summary}")
        print(f"DURATION: {report.duration_seconds}s | ACTIONS: {report.total_actions} | AI REQUESTS: {report.ai_request_count}")
        return 0 if report.status.value == "PASS" else 1
    finally:
        if server is not None:
            server.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="RecordOnce AI Runner")
    parser.add_argument("--cli", action="store_true", help="Run in headless/CLI mode")
    parser.add_argument("--demo", action="store_true", help="Start local HMS demo server")
    parser.add_argument("--url", default="", help="Target URL")
    parser.add_argument("--mode", choices=["auto", "ai", "replay"], default="auto", help="Execution mode")
    parser.add_argument("--record-url", default="", help="Start manual recorder on URL and save recording")
    parser.add_argument("--recording", type=int, default=None, help="Replay saved recording ID")
    parser.add_argument("--allow-host", default="", help="Additional authorized hostnames (comma-separated)")
    parser.add_argument("--ollama-url", default="", help="Ollama base URL (default: RECORDONCE_OLLAMA_URL / .env)")
    parser.add_argument("--model", default="", help="Ollama text model (default: RECORDONCE_TEXT_MODEL / .env)")
    parser.add_argument("--objective", default="Log in using {{TEST_USERNAME}} and {{TEST_PASSWORD}} and verify Welcome to HMS Dashboard is visible.")
    parser.add_argument("--expected", default="Welcome to HMS Dashboard")
    parser.add_argument("--username", default="", help="TEST_USERNAME (the demo server uses demo)")
    parser.add_argument("--password", default="", help="TEST_PASSWORD (the demo server uses demo123)")
    parser.add_argument("--headless", action="store_true", help="Run Chromium headless")
    args = parser.parse_args()
    if args.cli or args.record_url or args.recording is not None:
        return run_cli(args)

    from ui.main_window import launch_desktop_app

    return launch_desktop_app()


if __name__ == "__main__":
    raise SystemExit(main())
