"""Headless CLI runner for RecordOnce AI (CI/CD & automation, no PySide6 required)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.agent.runner import run_test_case
from core.credentials.manager import CredentialManager
from core.models import ExecutionStatus
from database.repositories.db import DatabaseManager
from reporting.exporters.exporter import ReportExporter
from services.datasets.service import DatasetService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="recordonce-cli", description="RecordOnce AI Headless Runner")
    sub = p.add_subparsers(dest="command", required=True)

    for cmd in ("run-case", "run-suite"):
        sp = sub.add_parser(cmd)
        if cmd == "run-case":
            sp.add_argument("--case-id", type=int, required=True)
        else:
            sp.add_argument("--suite-id", type=int, required=True)
            sp.add_argument("--failed-only", action="store_true")
        sp.add_argument("--mode", choices=["auto", "ai", "replay"], default="auto")
        sp.add_argument("--browser", choices=["chromium", "firefox", "webkit"], default="chromium")
        sp.add_argument("--headless", action="store_true", default=True)
        sp.add_argument("--build", default="")
        sp.add_argument("--env", default="Local")
        sp.add_argument("--cred-alias", default="")
        sp.add_argument("--dataset", default="")
        sp.add_argument("--junit", action="store_true")

    ex = sub.add_parser("explore", help="Log in and smoke-test every safe menu/tab (Auto Explore Menus)")
    ex.add_argument("--url", required=True, help="Login or start URL of the application")
    ex.add_argument("--cred-alias", default="", help="Saved keyring credential alias")
    ex.add_argument(
        "--allow-host", action="append", default=[],
        help="Extra allowed host (repeatable). The --url host:port is always allowed.",
    )
    ex.add_argument(
        "--asset-host", action="append", default=[],
        help="Extra host that images/scripts/APIs may load from (repeatable), e.g. a CDN. Never navigable.",
    )
    ex.add_argument("--max-menus", type=int, default=0, help="Max menus/tabs to visit (default: settings value)")
    ex.add_argument("--browser", choices=["chromium", "firefox", "webkit"], default="chromium")
    ex.add_argument("--headed", action="store_true", help="Show the browser (default is headless)")
    ex.add_argument("--env", default="Local")
    ex.add_argument("--junit", action="store_true")
    ex.add_argument(
        "--deep", action="store_true",
        help="Also test every non-destructive form: empty submit, malformed e-mail/URL/number, GET forms with sample data",
    )
    ex.add_argument(
        "--submit-forms", action="store_true",
        help="Implies --deep and ALSO submits sample data to POST forms (creates test data - never use on production)",
    )

    ex.add_argument(
        "--interact", action="store_true",
        help="Also try in-page Add/Edit/View buttons, search boxes and filters. Nothing is saved (writes are blocked).",
    )

    rb = sub.add_parser("restore-backup", help="Restore a Backup ZIP (database, projects, reports) before run-suite")
    rb.add_argument("--zip", required=True, help="Path to a backup created by Settings -> Backup Data")
    return p


def run_explore(args: argparse.Namespace, settings: AppSettings, db: DatabaseManager) -> int:
    """CI entry point for Auto Explore Menus. Credentials: --cred-alias, else RECORDONCE_USERNAME/PASSWORD."""
    from core.agent.menu_crawler import AuthenticatedMenuExplorer

    parts = urlsplit(args.url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        print(f"Invalid --url: {args.url}", file=sys.stderr)
        return 2
    try:
        target = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
    except ValueError:
        print(f"Invalid port in --url: {args.url}", file=sys.stderr)
        return 2
    settings.execution.headless = not args.headed
    settings.execution.allowed_hosts = list(dict.fromkeys([target, *args.allow_host]))
    settings.execution.replay_step_delay_sec = 0.0
    settings.execution.allowed_asset_hosts = list(
        dict.fromkeys([*settings.execution.allowed_asset_hosts, *args.asset_host])
    )
    if args.max_menus > 0:
        settings.execution.max_actions = args.max_menus

    username = os.getenv("RECORDONCE_USERNAME", "")
    password = os.getenv("RECORDONCE_PASSWORD", "")
    if args.cred_alias:
        sec = CredentialManager(db).get_secrets_for_alias(args.cred_alias)
        username = sec.get("TEST_USERNAME", username)
        password = sec.get("TEST_PASSWORD", password)

    report = AuthenticatedMenuExplorer(settings).run(
        url=args.url,
        username=username,
        password=password,
        environment_name=args.env,
        event_callback=lambda ev: print(ev["text"]) if ev.get("type") == "log" else None,
        deep=bool(args.deep or args.submit_forms),
        submit_forms=bool(args.submit_forms),
        interact=bool(args.interact),
    )
    db.save_execution_report(report, project_name=report.project_name, environment_name=args.env, test_case_id=None)
    if args.junit:
        print(f"JUnit XML written to: {ReportExporter().export_junit_xml([report])}")
    print(f"[{report.status.value}] {report.run_id} ({report.mode}) - {report.summary}")
    for g in report.goals:
        print(f"  {'OK  ' if g.status.value == 'Completed' else 'FAIL'} {g.description}: {g.actual_result}")
    return 0 if report.status == ExecutionStatus.PASS else 1


def main(argv: list[str] | None = None) -> int:
    # Page labels can hold any character (emoji included); piped Windows output is cp1252 and would crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "restore-backup":
        from services.backup.service import BackupService

        zip_path = Path(args.zip)
        if not zip_path.is_file():
            print(f"Backup not found: {zip_path}", file=sys.stderr)
            return 2
        restored = BackupService().restore_backup(zip_path)
        print(f"Restored {len(restored)} file(s): {', '.join(restored) or '(none)'}")
        return 0 if restored else 1
    settings = AppSettings()
    settings.execution.headless = bool(getattr(args, "headless", True))
    settings.execution.browser_type = args.browser
    settings.ensure_storage_dirs()

    db = DatabaseManager()
    if args.command == "explore":
        return run_explore(args, settings, db)
    secrets = CredentialManager(db).get_secrets_for_alias(args.cred_alias) if args.cred_alias else {}
    orch = AgentOrchestrator(settings=settings)
    exporter = ReportExporter()

    ds_rows = None
    if args.dataset:
        for ds in DatasetService(db).list_datasets():
            if ds.name == args.dataset:
                ds_rows = DatasetService(db).get_rows(ds, enabled_only=True)
                break

    reports = []
    if args.command == "run-case":
        tc = TestCaseService(db).get(args.case_id)
        if tc is None:
            print(f"TestCase {args.case_id} not found", file=sys.stderr)
            return 2
        rows = ds_rows or [None]
        for row in rows:
            rep = run_test_case(
                tc,
                mode=args.mode,
                db=db,
                settings=settings,
                orchestrator=orch,
                secrets=secrets,
                dataset_row=row,
            )
            rep.build_version = args.build
            rep.environment_name = args.env
            db.save_execution_report(rep, project_name=tc.project_name, environment_name=args.env, test_case_id=tc.id)
            reports.append(rep)
    else:
        reports = TestSuiteService(db).run_suite(
            args.suite_id,
            orch,
            secrets=secrets,
            dataset_rows=ds_rows,
            environment_name=args.env,
            mode=args.mode,
            failed_only=bool(args.failed_only),
        )

    if args.junit and reports:
        xml_path = exporter.export_junit_xml(reports)
        print(f"JUnit XML written to: {xml_path}")

    for r in reports:
        print(f"[{r.status.value}] {r.run_id} ({r.mode}) - {r.summary}")

    all_passed = bool(reports) and all(r.status == ExecutionStatus.PASS for r in reports)
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
