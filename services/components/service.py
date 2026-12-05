"""Reusable parameterized workflow components service (Milestone 3)."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from core.models import AssertionSpec, RecordedStep
from database.models.entities import RecordingRow, ReusableComponentRow, TestCaseRow, utcnow
from database.repositories.db import DatabaseManager


class ComponentService:
    """Manage versioned reusable workflow components (e.g. Login, Logout, Create Patient)."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def save_component(
        self,
        name: str,
        steps: list[RecordedStep],
        assertions: list[AssertionSpec] | None = None,
        parameters: list[str] | None = None,
        description: str = "",
    ) -> ReusableComponentRow:
        steps_payload = json.dumps([s.model_dump() for s in steps])
        assert_payload = json.dumps([a.model_dump() for a in (assertions or [])])
        params_payload = json.dumps(list(parameters or []))

        with self.db.session() as db:
            existing = db.query(ReusableComponentRow).filter_by(name=name.strip()).first()
            if existing:
                existing.description = description.strip()
                existing.version += 1
                existing.parameters_json = params_payload
                existing.steps_json = steps_payload
                existing.assertions_json = assert_payload
                existing.updated_at = utcnow()
                row = existing
            else:
                row = ReusableComponentRow(
                    name=name.strip(),
                    description=description.strip(),
                    version=1,
                    parameters_json=params_payload,
                    steps_json=steps_payload,
                    assertions_json=assert_payload,
                )
                db.add(row)
            db.commit()
            db.refresh(row)
            return row

    def list_components(self) -> list[ReusableComponentRow]:
        with self.db.session() as db:
            return db.query(ReusableComponentRow).order_by(ReusableComponentRow.name.asc()).all()

    @staticmethod
    def instantiate(
        component: ReusableComponentRow,
        param_overrides: dict[str, str] | None = None,
    ) -> tuple[list[RecordedStep], list[AssertionSpec]]:
        """Expand a reusable component into fresh RecordedSteps and AssertionSpecs with new step_ids."""
        overrides = param_overrides or {}
        raw_steps: list[dict[str, Any]] = json.loads(component.steps_json or "[]")
        raw_asserts: list[dict[str, Any]] = json.loads(component.assertions_json or "[]")

        id_map: dict[str, str] = {}
        steps: list[RecordedStep] = []
        for idx, sd in enumerate(raw_steps, start=1):
            st = RecordedStep.model_validate(sd)
            old_id = st.step_id
            new_id = uuid4().hex[:8]
            id_map[old_id] = new_id
            st.step_id = new_id
            st.index = idx
            st.comment = st.comment or f"[Component: {component.name} v{component.version}]"
            for k, v in overrides.items():
                st.value = st.value.replace(f"{{{{{k}}}}}", v)
            steps.append(st)

        assertions: list[AssertionSpec] = []
        for ad in raw_asserts:
            sp = AssertionSpec.model_validate(ad)
            if sp.step_id and sp.step_id in id_map:
                sp.step_id = id_map[sp.step_id]
            for k, v in overrides.items():
                sp.expected_value = sp.expected_value.replace(f"{{{{{k}}}}}", v)
            assertions.append(sp)

        return steps, assertions

    def find_affected_test_cases(self, component_name: str) -> list[TestCaseRow]:
        """Find test cases whose active recording references this component."""
        marker = f"[Component: {component_name}"
        affected: list[TestCaseRow] = []
        with self.db.session() as db:
            rows = db.query(RecordingRow).filter(RecordingRow.is_active.is_(True)).all()
            tc_ids = {r.test_case_id for r in rows if marker in (r.json or "")}
            if tc_ids:
                affected = db.query(TestCaseRow).filter(TestCaseRow.id.in_(tc_ids)).all()
        return affected
