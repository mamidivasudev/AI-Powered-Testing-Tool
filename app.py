"""RecordOnce AI — Entry Point (PySide6 Desktop UI + CLI Runner)."""

from __future__ import annotations

import argparse

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from demo_application.server import HMSDemoServer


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

    server: HMSDemoServer | None = None
    target_url = args.url
    if args.demo or not target_url:
        args.username = args.username or "demo"
        args.password = args.password or "demo123"
        server = HMSDemoServer()
        target_url = server.start() + "/login"
        print(f"Started local HMS Demo Server at {target_url}")

    try:
        orchestrator = AgentOrchestrator(settings=settings, log_callback=print)
        secrets = {}
        if args.username:
            secrets["TEST_USERNAME"] = args.username
        if args.password:
            secrets["TEST_PASSWORD"] = args.password
        report = orchestrator.run(
            url=target_url,
            objective=args.objective,
            expected_results=[e.strip() for e in args.expected.split("|") if e.strip()],
            secrets=secrets,
        )
        print(f"\nFINAL STATUS: {report.status.value}")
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
    parser.add_argument("--allow-host", default="", help="Additional authorized hostnames (comma-separated)")
    parser.add_argument("--ollama-url", default="", help="Ollama base URL (default: RECORDONCE_OLLAMA_URL / .env)")
    parser.add_argument("--model", default="", help="Ollama text model (default: RECORDONCE_TEXT_MODEL / .env)")
    parser.add_argument("--objective", default="Log in using {{TEST_USERNAME}} and {{TEST_PASSWORD}} and verify Welcome to HMS Dashboard is visible.")
    parser.add_argument("--expected", default="Welcome to HMS Dashboard")
    parser.add_argument("--username", default="", help="TEST_USERNAME (the demo server uses demo)")
    parser.add_argument("--password", default="", help="TEST_PASSWORD (the demo server uses demo123)")
    parser.add_argument("--headless", action="store_true", help="Run Chromium headless")
    args = parser.parse_args()
    if args.cli:
        return run_cli(args)

    from ui.main_window import launch_desktop_app

    return launch_desktop_app()


if __name__ == "__main__":
    raise SystemExit(main())
