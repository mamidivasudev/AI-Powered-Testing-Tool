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
    ) -> TestCaseRow:
        with self.db.session() as db:
            tc = TestCaseRow(
                project_name=project_name,
                name=name.strip(),
                module=module.strip(),
                description=description.strip(),
                url=url.strip(),
                instruction=instruction.strip(),
                expected_results=expected_results.strip(),
                priority=priority,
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
