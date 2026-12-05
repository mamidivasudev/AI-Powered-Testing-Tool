"""CRUD, versioning, and duplication for Test Cases (Section 25)."""

from __future__ import annotations


from database.models.entities import TestCaseRow, TestCaseVersionRow, utcnow
from database.repositories.db import DatabaseManager


class TestCaseService:
    """Manages persistent test cases and version history in SQLite."""

    __test__ = False  # not a pytest test class

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create(
        self,
        name: str,
        instruction: str,
        expected_results: str,
        url: str = "",
        project_name: str = "Hospital Management",
        module: str = "General",
        priority: str = "Medium",
        tags: str = "",
        description: str = "",
        submodule: str = "",
        test_scenario: str = "",
        test_objective: str = "",
        test_type: str = "Functional",
        preconditions: str = "",
        postconditions: str = "",
        execution_mode: str = "auto",
        lifecycle_status: str = "Draft",
        automation_status: str = "Manual",
        created_by: str = "QA Tester",
        assigned_tester: str = "",
        reviewed_by: str = "",
    ) -> TestCaseRow:
        with self.db.session() as db:
            tc = TestCaseRow(
                project_name=project_name,
                name=name.strip(),
                module=module.strip(),
                submodule=submodule.strip(),
                test_scenario=test_scenario.strip(),
                test_objective=test_objective.strip(),
                test_type=test_type,
                description=description.strip(),
                preconditions=preconditions.strip(),
                postconditions=postconditions.strip(),
                url=url.strip(),
                instruction=instruction.strip(),
                expected_results=expected_results.strip(),
                priority=priority,
                execution_mode=execution_mode,
                lifecycle_status=lifecycle_status,
                automation_status=automation_status,
                created_by=created_by.strip(),
                assigned_tester=assigned_tester.strip(),
                reviewed_by=reviewed_by.strip(),
                tags=tags.strip(),
                version=1,
            )
            db.add(tc)
            db.flush()
            db.add(
                TestCaseVersionRow(
                    test_case_id=tc.id,
                    version=1,
                    instruction=tc.instruction,
                    expected_results=tc.expected_results,
                )
            )
            db.commit()
            db.refresh(tc)
            return tc

    def update(
        self,
        test_case_id: int,
        name: str,
        instruction: str,
        expected_results: str,
        url: str = "",
        module: str = "General",
        priority: str = "Medium",
        tags: str = "",
        description: str | None = None,
        submodule: str | None = None,
        test_scenario: str | None = None,
        test_objective: str | None = None,
        test_type: str | None = None,
        preconditions: str | None = None,
        postconditions: str | None = None,
        execution_mode: str | None = None,
        lifecycle_status: str | None = None,
        automation_status: str | None = None,
        assigned_tester: str | None = None,
        reviewed_by: str | None = None,
    ) -> TestCaseRow:
        with self.db.session() as db:
            tc = db.get(TestCaseRow, test_case_id)
            if tc is None:
                raise ValueError(f"TestCase {test_case_id} not found")
            tc.name = name.strip()
            tc.module = module.strip()
            tc.url = url.strip()
            tc.instruction = instruction.strip()
            tc.expected_results = expected_results.strip()
            tc.priority = priority
            tc.tags = tags.strip()
            if description is not None:
                tc.description = description.strip()
            if submodule is not None:
                tc.submodule = submodule.strip()
            if test_scenario is not None:
                tc.test_scenario = test_scenario.strip()
            if test_objective is not None:
                tc.test_objective = test_objective.strip()
            if test_type is not None:
                tc.test_type = test_type
            if preconditions is not None:
                tc.preconditions = preconditions.strip()
            if postconditions is not None:
                tc.postconditions = postconditions.strip()
            if execution_mode is not None:
                tc.execution_mode = execution_mode
            if lifecycle_status is not None:
                tc.lifecycle_status = lifecycle_status
            if automation_status is not None:
                tc.automation_status = automation_status
            if assigned_tester is not None:
                tc.assigned_tester = assigned_tester.strip()
            if reviewed_by is not None:
                tc.reviewed_by = reviewed_by.strip()
            tc.version += 1
            tc.updated_at = utcnow()
            db.add(
                TestCaseVersionRow(
                    test_case_id=tc.id,
                    version=tc.version,
                    instruction=tc.instruction,
                    expected_results=tc.expected_results,
                )
            )
            db.commit()
            db.refresh(tc)
            return tc

    def duplicate(self, test_case_id: int) -> TestCaseRow:
        with self.db.session() as db:
            src = db.get(TestCaseRow, test_case_id)
            if src is None:
                raise ValueError(f"TestCase {test_case_id} not found")
        return self.create(
            name=f"{src.name} (Copy)",
            instruction=src.instruction,
            expected_results=src.expected_results,
            url=src.url,
            project_name=src.project_name,
            module=src.module,
            priority=src.priority,
            tags=src.tags,
            description=src.description,
        )

    def list_all(self, project_name: str | None = None) -> list[TestCaseRow]:
        with self.db.session() as db:
            q = db.query(TestCaseRow)
            if project_name:
                q = q.filter(TestCaseRow.project_name == project_name)
            return q.order_by(TestCaseRow.id.desc()).all()

    def get(self, test_case_id: int) -> TestCaseRow | None:
        with self.db.session() as db:
            return db.get(TestCaseRow, test_case_id)

    def delete(self, test_case_id: int) -> None:
        with self.db.session() as db:
            tc = db.get(TestCaseRow, test_case_id)
            if tc:
                db.delete(tc)
                db.commit()
