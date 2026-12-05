"""Test Suite management, filtering, failed-test reruns, and isolated execution (Section 26 + Milestone 3)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Literal

from core.agent.orchestrator import AgentOrchestrator
from core.agent.runner import run_test_case
from core.models import ExecutionReport, ExecutionStatus
from database.models.entities import ExecutionRunRow, SuiteTestCaseRow, TestCaseRow, TestSuiteRow
from database.repositories.db import DatabaseManager


class TestSuiteService:
    """Manages test suites and executes grouped test cases sequentially or in isolated parallel contexts."""

    __test__ = False  # not a pytest test class

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create_suite(
        self,
        name: str,
        test_case_ids: list[int],
        description: str = "",
        stop_on_failure: bool = False,
        suite_type: str = "Regression",
        tags: str = "",
        priority: str = "Medium",
        parallel: bool = False,
    ) -> TestSuiteRow:
        with self.db.session() as db:
            suite = TestSuiteRow(
                name=name.strip(),
                description=description.strip(),
                suite_type=suite_type,
                tags=tags.strip(),
                priority=priority,
                stop_on_failure=stop_on_failure,
                parallel=parallel,
            )
            db.add(suite)
            db.flush()
            for idx, tc_id in enumerate(test_case_ids):
                db.add(SuiteTestCaseRow(suite_id=suite.id, test_case_id=tc_id, order_index=idx))
            db.commit()
            db.refresh(suite)
            return suite

    def edit_suite(
        self,
        suite_id: int,
        name: str | None = None,
        test_case_ids: list[int] | None = None,
        stop_on_failure: bool | None = None,
        suite_type: str | None = None,
        tags: str | None = None,
        parallel: bool | None = None,
    ) -> TestSuiteRow:
        with self.db.session() as db:
            suite = db.get(TestSuiteRow, suite_id)
            if suite is None:
                raise ValueError(f"TestSuite {suite_id} not found")
            if name is not None:
                suite.name = name.strip()
            if stop_on_failure is not None:
                suite.stop_on_failure = stop_on_failure
            if suite_type is not None:
                suite.suite_type = suite_type
            if tags is not None:
                suite.tags = tags.strip()
            if parallel is not None:
                suite.parallel = parallel
            if test_case_ids is not None:
                db.query(SuiteTestCaseRow).filter_by(suite_id=suite_id).delete()
                for idx, tc_id in enumerate(test_case_ids):
                    db.add(SuiteTestCaseRow(suite_id=suite_id, test_case_id=tc_id, order_index=idx))
            db.commit()
            db.refresh(suite)
            return suite

    def duplicate_suite(self, suite_id: int) -> TestSuiteRow:
        with self.db.session() as db:
            src = db.get(TestSuiteRow, suite_id)
            if src is None:
                raise ValueError(f"TestSuite {suite_id} not found")
        cases = self.get_suite_cases(suite_id)
        return self.create_suite(
            name=f"{src.name} (Copy)",
            test_case_ids=[c.id for c in cases],
            description=src.description,
            stop_on_failure=src.stop_on_failure,
            suite_type=src.suite_type,
            tags=src.tags,
            priority=src.priority,
            parallel=src.parallel,
        )

    def delete_suite(self, suite_id: int) -> None:
        with self.db.session() as db:
            suite = db.get(TestSuiteRow, suite_id)
            if suite is not None:
                db.delete(suite)
                db.commit()

    def list_suites(self, include_archived: bool = False) -> list[TestSuiteRow]:
        with self.db.session() as db:
            q = db.query(TestSuiteRow)
            if not include_archived:
                q = q.filter(TestSuiteRow.archived.is_(False))
            return q.order_by(TestSuiteRow.id.desc()).all()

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

    def filter_cases(
        self,
        suite_id: int,
        module: str | None = None,
        priority: str | None = None,
        tag: str | None = None,
    ) -> list[TestCaseRow]:
        cases = self.get_suite_cases(suite_id)
        out: list[TestCaseRow] = []
        for tc in cases:
            if module and tc.module.lower() != module.lower():
                continue
            if priority and tc.priority.lower() != priority.lower():
                continue
            if tag and tag.lower() not in (tc.tags or "").lower():
                continue
            out.append(tc)
        return out

    def get_failed_case_ids(self, suite_id: int) -> list[int]:
        """Return test case IDs in the suite whose most recent run did not PASS."""
        cases = self.get_suite_cases(suite_id)
        failed_ids: list[int] = []
        with self.db.session() as db:
            for tc in cases:
                last_run = (
                    db.query(ExecutionRunRow)
                    .filter(ExecutionRunRow.test_case_id == tc.id)
                    .order_by(ExecutionRunRow.id.desc())
                    .first()
                )
                if last_run is None or last_run.status != ExecutionStatus.PASS.value:
                    failed_ids.append(tc.id)
        return failed_ids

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
        mode: Literal["auto", "ai", "replay"] = "auto",
        only_case_ids: list[int] | None = None,
        failed_only: bool = False,
        parallel: bool | None = None,
        max_workers: int = 2,
    ) -> list[ExecutionReport]:
        """Run suite cases (optionally filtered, failed-only, or isolated parallel)."""
        with self.db.session() as db:
            suite = db.get(TestSuiteRow, suite_id)
            if suite is None:
                raise ValueError(f"TestSuite {suite_id} not found")
            stop_on_failure = suite.stop_on_failure
            use_parallel = suite.parallel if parallel is None else parallel

        cases = self.get_suite_cases(suite_id)
        if failed_only:
            failed_set = set(self.get_failed_case_ids(suite_id))
            cases = [c for c in cases if c.id in failed_set]
        if only_case_ids is not None:
            allowed = set(only_case_ids)
            cases = [c for c in cases if c.id in allowed]

        rows: list[dict[str, Any] | None] = list(dataset_rows) if dataset_rows else [None]
        tasks = [(tc, row) for tc in cases for row in rows]
        reports: list[ExecutionReport] = []

        def _exec_one(tc: TestCaseRow, row: dict[str, Any] | None, isolated: bool) -> ExecutionReport:
            local_orch = (
                AgentOrchestrator(settings=orchestrator.settings.model_copy())
                if isolated
                else orchestrator
            )
            rep = run_test_case(
                tc,
                mode=mode,
                db=self.db,
                settings=orchestrator.settings,
                orchestrator=local_orch,
                url_override=tc.url or default_url,
                secrets=secrets,
                dataset_row=row,
                stop_event=stop_event,
            )
            self.db.save_execution_report(
                rep,
                project_name=project_name,
                environment_name=environment_name,
                test_case_id=tc.id,
                suite_id=suite_id,
            )
            return rep

        if use_parallel and len(tasks) > 1 and not stop_on_failure:
            with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(tasks)))) as pool:
                fut_map = {pool.submit(_exec_one, tc, row, True): tc for tc, row in tasks}
                for fut in as_completed(fut_map):
                    tc = fut_map[fut]
                    rep = fut.result()
                    reports.append(rep)
                    if on_case_done:
                        on_case_done(tc, rep)
            return reports

        for tc, row in tasks:
            if stop_event is not None and stop_event.is_set():
                return reports
            rep = _exec_one(tc, row, False)
            reports.append(rep)
            if on_case_done:
                on_case_done(tc, rep)
            if stop_on_failure and rep.status != ExecutionStatus.PASS:
                return reports
        return reports
