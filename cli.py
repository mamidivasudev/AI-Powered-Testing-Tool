"""Headless CLI runner for RecordOnce AI (CI/CD & automation, no PySide6 required)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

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
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = AppSettings()
    settings.execution.headless = bool(args.headless)
    settings.execution.browser_type = args.browser
    settings.ensure_storage_dirs()

    db = DatabaseManager()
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
