"""Test Suite management and sequential execution (Section 26)."""

from __future__ import annotations

import threading
from typing import Any, Callable

from core.agent.orchestrator import AgentOrchestrator
from core.models import ExecutionReport, ExecutionStatus
from database.models.entities import SuiteTestCaseRow, TestCaseRow, TestSuiteRow
from database.repositories.db import DatabaseManager
from services.datasets.service import DatasetService


class TestSuiteService:
    """Manages test suites and executes grouped test cases sequentially."""

    __test__ = False  # not a pytest test class

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_suite(
        self,
        name: str,
        test_case_ids: list[int],
        description: str = "",
        stop_on_failure: bool = False,
    ) -> TestSuiteRow:
        with self.db.session() as db:
            suite = TestSuiteRow(
                name=name.strip(),
                description=description.strip(),
                stop_on_failure=stop_on_failure,
            )
            db.add(suite)
            db.flush()
            for idx, tc_id in enumerate(test_case_ids):
                db.add(SuiteTestCaseRow(suite_id=suite.id, test_case_id=tc_id, order_index=idx))
            db.commit()
            db.refresh(suite)
            return suite

    def list_suites(self) -> list[TestSuiteRow]:
        with self.db.session() as db:
            return db.query(TestSuiteRow).order_by(TestSuiteRow.id.desc()).all()

    def get_suite_cases(self, suite_id: int) -> list[TestCaseRow]:
        with self.db.session() as db:
            links = (
                db.query(SuiteTestCaseRow)
                .filter_by(suite_id=suite_id)
                .order_by(SuiteTestCaseRow.order_index)
                .all()
            )
            cases: list[TestCaseRow] = []
            for link in links:
                tc = db.get(TestCaseRow, link.test_case_id)
                if tc:
                    cases.append(tc)
            return cases

    def run_suite(
        self,
        suite_id: int,
        orchestrator: AgentOrchestrator,
        default_url: str = "",
        secrets: dict[str, str] | None = None,
        on_case_done: Callable[[TestCaseRow, ExecutionReport], None] | None = None,
        dataset_rows: list[dict[str, Any]] | None = None,
        stop_event: threading.Event | None = None,
        project_name: str = "Hospital Management",
        environment_name: str = "Local",
    ) -> list[ExecutionReport]:
        """Run every case of a suite sequentially.

        With `dataset_rows`, each case runs once per row; {{column}}, {{TIMESTAMP}} and
        {{UNIQUE_ID}} placeholders in url / instruction / expected results are rendered per row.
        {{TEST_USERNAME}} / {{TEST_PASSWORD}} are NOT touched here (they come from `secrets`).
        """
        with self.db.session() as db:
            suite = db.get(TestSuiteRow, suite_id)
            if suite is None:
                raise ValueError(f"TestSuite {suite_id} not found")
            stop_on_failure = suite.stop_on_failure

        cases = self.get_suite_cases(suite_id)
        rows: list[dict[str, Any] | None] = list(dataset_rows) if dataset_rows else [None]
        reports: list[ExecutionReport] = []
        for tc in cases:
            for row in rows:
                if stop_event is not None and stop_event.is_set():
                    return reports
                render = (lambda t: DatasetService.render_template(t, row)) if row is not None else (lambda t: t)
                target_url = render(tc.url or default_url)
                instruction = render(tc.instruction)
                expected = [e.strip() for e in render(tc.expected_results).split("|") if e.strip()]
                rep = orchestrator.run(
                    url=target_url,
                    objective=instruction,
                    expected_results=expected,
                    secrets=secrets,
                    stop_event=stop_event,
                )
                self.db.save_execution_report(
                    rep,
                    project_name=project_name,
                    environment_name=environment_name,
                    test_case_id=tc.id,
                    suite_id=suite_id,
                )
                reports.append(rep)
                if on_case_done:
                    on_case_done(tc, rep)
                if stop_on_failure and rep.status != ExecutionStatus.PASS:
                    return reports
        return reports
