"""Requirement management, document import, and Requirement Traceability Matrix (Milestone 5)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from openpyxl import load_workbook

from core.models import ExecutionStatus
from database.models.entities import (
    DefectRow,
    ExecutionRunRow,
    RequirementRow,
    RequirementTestCaseRow,
    TestCaseRow,
)
from database.repositories.db import DatabaseManager


class RequirementService:
    """Manage requirements, link to test cases, import docs, and compute RTM."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def create(
        self,
        title: str,
        description: str = "",
        acceptance_criteria: str = "",
        business_rules: str = "",
        module: str = "General",
        priority: str = "Medium",
        project_name: str = "Hospital Management",
        req_code: str = "",
        source_doc: str = "",
        is_ai_draft: bool = False,
    ) -> RequirementRow:
        code = req_code.strip() or f"REQ-{uuid4().hex[:6].upper()}"
        with self.db.session() as db:
            row = RequirementRow(
                req_code=code,
                project_name=project_name,
                title=title.strip(),
                description=description.strip(),
                acceptance_criteria=acceptance_criteria.strip(),
                business_rules=business_rules.strip(),
                module=module.strip(),
                priority=priority,
                status="Draft" if is_ai_draft else "Approved",
                source_doc=source_doc,
                is_ai_draft=is_ai_draft,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return row

    def list_all(self, project_name: str | None = None) -> list[RequirementRow]:
        with self.db.session() as db:
            q = db.query(RequirementRow)
            if project_name:
                q = q.filter(RequirementRow.project_name == project_name)
            return q.order_by(RequirementRow.id.desc()).all()

    def link_test_case(self, requirement_id: int, test_case_id: int) -> None:
        with self.db.session() as db:
            exists = (
                db.query(RequirementTestCaseRow)
                .filter_by(requirement_id=requirement_id, test_case_id=test_case_id)
                .first()
            )
            if not exists:
                db.add(RequirementTestCaseRow(requirement_id=requirement_id, test_case_id=test_case_id))
                db.commit()

    def import_from_file(self, path: Path, project_name: str = "Hospital Management") -> list[RequirementRow]:
        """Import requirements from TXT, Markdown, CSV, JSON, or Excel (.xlsx)."""
        suf = path.suffix.lower()
        created: list[RequirementRow] = []
        if suf in (".txt", ".md"):
            for idx, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                line = raw.strip().lstrip("-*# ")
                if line:
                    created.append(self.create(title=line[:180], description=line, project_name=project_name, source_doc=path.name))
        elif suf == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    created.append(
                        self.create(
                            title=str(r.get("title") or r.get("Title") or "Imported Req"),
                            description=str(r.get("description") or r.get("Description") or ""),
                            acceptance_criteria=str(r.get("acceptance_criteria") or ""),
                            module=str(r.get("module") or "General"),
                            priority=str(r.get("priority") or "Medium"),
                            project_name=project_name,
                            req_code=str(r.get("req_code") or ""),
                            source_doc=path.name,
                        )
                    )
        elif suf == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else data.get("requirements", [])
            for r in items:
                created.append(
                    self.create(
                        title=str(r.get("title", "Imported Req")),
                        description=str(r.get("description", "")),
                        acceptance_criteria=str(r.get("acceptance_criteria", "")),
                        module=str(r.get("module", "General")),
                        priority=str(r.get("priority", "Medium")),
                        project_name=project_name,
                        req_code=str(r.get("req_code", "")),
                        source_doc=path.name,
                    )
                )
        elif suf == ".xlsx":
            wb = load_workbook(path, read_only=True, data_only=True)
            ws = wb.active
            it = ws.iter_rows(values_only=True)
            headers = [str(h or "").strip().lower() for h in next(it, ())]
            for row in it:
                d = {headers[i]: ("" if v is None else str(v)) for i, v in enumerate(row) if i < len(headers)}
                if d.get("title"):
                    created.append(
                        self.create(
                            title=d["title"],
                            description=d.get("description", ""),
                            acceptance_criteria=d.get("acceptance_criteria", ""),
                            module=d.get("module", "General"),
                            priority=d.get("priority", "Medium"),
                            project_name=project_name,
                            req_code=d.get("req_code", ""),
                            source_doc=path.name,
                        )
                    )
            wb.close()
        else:
            raise ValueError(f"Unsupported requirement file format: {path.suffix}")
        return created

    def build_rtm(self, project_name: str | None = None) -> list[dict[str, Any]]:
        """Compute Requirement Traceability Matrix (RTM) with coverage & defect status."""
        reqs = self.list_all(project_name=project_name)
        matrix: list[dict[str, Any]] = []
        with self.db.session() as db:
            for req in reqs:
                links = db.query(RequirementTestCaseRow).filter_by(requirement_id=req.id).all()
                tc_ids = [l.test_case_id for l in links]
                tcs = db.query(TestCaseRow).filter(TestCaseRow.id.in_(tc_ids)).all() if tc_ids else []
                passed = failed = blocked = untested = 0
                for tc in tcs:
                    last = (
                        db.query(ExecutionRunRow)
                        .filter(ExecutionRunRow.test_case_id == tc.id)
                        .order_by(ExecutionRunRow.id.desc())
                        .first()
                    )
                    if last is None:
                        untested += 1
                    elif last.status == ExecutionStatus.PASS.value:
                        passed += 1
                    elif last.status == ExecutionStatus.BLOCKED.value:
                        blocked += 1
                    else:
                        failed += 1

                open_defects = (
                    db.query(DefectRow)
                    .filter(DefectRow.requirement_id == req.id, DefectRow.status != "Closed")
                    .count()
                )
                if not tcs:
                    cov = "Uncovered"
                elif failed > 0 or open_defects > 0:
                    cov = "Failed / At Risk"
                elif untested == len(tcs):
                    cov = "Not Executed"
                elif passed == len(tcs):
                    cov = "Covered & Passed"
                else:
                    cov = "Partial"

                matrix.append(
                    {
                        "requirement_id": req.id,
                        "req_code": req.req_code,
                        "title": req.title,
                        "linked_test_cases": [f"{t.id}: {t.name}" for t in tcs],
                        "linked_count": len(tcs),
                        "passed": passed,
                        "failed": failed,
                        "blocked": blocked,
                        "untested": untested,
                        "open_defects": open_defects,
                        "coverage_status": cov,
                    }
                )
        return matrix
