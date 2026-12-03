"""Test Suite management and sequential execution (Section 26)."""

from __future__ import annotations

from typing import Callable

from core.agent.orchestrator import AgentOrchestrator
from core.models import ExecutionReport, ExecutionStatus
from database.models.entities import SuiteTestCaseRow, TestCaseRow, TestSuiteRow
from database.repositories.db import DatabaseManager


class TestSuiteService:
    """Manages test suites and executes grouped test cases sequentially."""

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
    ) -> list[ExecutionReport]:
        with self.db.session() as db:
            suite = db.get(TestSuiteRow, suite_id)
            if suite is None:
                raise ValueError(f"TestSuite {suite_id} not found")
            stop_on_failure = suite.stop_on_failure

        cases = self.get_suite_cases(suite_id)
        reports: list[ExecutionReport] = []
        for tc in cases:
            target_url = tc.url or default_url
            expected = [e.strip() for e in tc.expected_results.split("|") if e.strip()]
            rep = orchestrator.run(
                url=target_url,
                objective=tc.instruction,
                expected_results=expected,
                secrets=secrets,
            )
            self.db.save_execution_report(rep, test_case_id=tc.id, suite_id=suite_id)
            reports.append(rep)
            if on_case_done:
                on_case_done(tc, rep)
            if stop_on_failure and rep.status != ExecutionStatus.PASS:
                break
        return reports
