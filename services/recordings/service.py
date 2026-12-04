"""CRUD, versioning, and replay stats for saved Recordings (Section 4)."""

from __future__ import annotations

import re
from datetime import datetime

from core.models import Recording
from database.models.entities import RecordingRow
from database.repositories.db import DatabaseManager


_PLACEHOLDER_ONLY_RE = re.compile(r"^\{\{[A-Za-z0-9_]+\}\}$")


def validate_recording_secret_free(recording: Recording) -> None:
    """Reject any recording that stores a non-placeholder value for a password input."""
    for step in recording.steps:
        if step.element_fingerprint.get("input_type", "").lower() == "password":
            val = (step.value or "").strip()
            if val and not _PLACEHOLDER_ONLY_RE.match(val):
                raise ValueError(
                    f"Refusing to load/save recording: step {step.index} has a raw password value instead of a {{{{PLACEHOLDER}}}}"
                )


class RecordingService:
    """Manages versioned Recordings in SQLite."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def _to_model(row: RecordingRow) -> Recording:
        rec = Recording.model_validate_json(row.json)
        rec.id = row.id
        rec.test_case_id = row.test_case_id
        rec.version = row.version
        return rec

    def save(
        self,
        test_case_id: int,
        recording: Recording,
        make_active: bool = True,
    ) -> Recording:
        validate_recording_secret_free(recording)
        with self.db.session() as db:
            existing = (
                db.query(RecordingRow)
                .filter(RecordingRow.test_case_id == test_case_id)
                .order_by(RecordingRow.version.desc())
                .all()
            )
            next_ver = (existing[0].version + 1) if existing else 1
            if make_active:
                for row in existing:
                    row.is_active = False

            rec_copy = recording.model_copy(deep=True)
            rec_copy.test_case_id = test_case_id
            rec_copy.version = next_ver

            row = RecordingRow(
                test_case_id=test_case_id,
                version=next_ver,
                source=rec_copy.source,
                json=rec_copy.model_dump_json(),
                is_active=make_active,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            rec_copy.id = row.id
            row.json = rec_copy.model_dump_json()
            db.commit()
            return rec_copy

    def get_active(self, test_case_id: int) -> Recording | None:
        with self.db.session() as db:
            row = (
                db.query(RecordingRow)
                .filter(RecordingRow.test_case_id == test_case_id, RecordingRow.is_active.is_(True))
                .order_by(RecordingRow.version.desc())
                .first()
            )
            return self._to_model(row) if row else None

    def get(self, recording_id: int) -> Recording | None:
        with self.db.session() as db:
            row = db.get(RecordingRow, recording_id)
            return self._to_model(row) if row else None

    def list(self, test_case_id: int) -> list[tuple[Recording, bool]]:
        with self.db.session() as db:
            rows = (
                db.query(RecordingRow)
                .filter(RecordingRow.test_case_id == test_case_id)
                .order_by(RecordingRow.version.desc())
                .all()
            )
            return [(self._to_model(r), bool(r.is_active)) for r in rows]

    def activate(self, recording_id: int) -> Recording | None:
        with self.db.session() as db:
            target = db.get(RecordingRow, recording_id)
            if target is None:
                return None
            siblings = db.query(RecordingRow).filter(RecordingRow.test_case_id == target.test_case_id).all()
            for s in siblings:
                s.is_active = s.id == recording_id
            db.commit()
            db.refresh(target)
            return self._to_model(target)

    def delete(self, recording_id: int) -> None:
        with self.db.session() as db:
            row = db.get(RecordingRow, recording_id)
            if row:
                db.delete(row)
                db.commit()

    def update_recording(self, recording_id: int, recording: Recording) -> Recording | None:
        validate_recording_secret_free(recording)
        with self.db.session() as db:
            row = db.get(RecordingRow, recording_id)
            if row is None:
                return None
            rec_copy = recording.model_copy(deep=True)
            rec_copy.id = row.id
            rec_copy.test_case_id = row.test_case_id
            rec_copy.version = row.version
            row.json = rec_copy.model_dump_json()
            db.commit()
            return rec_copy

    def record_result(
        self,
        recording_id: int,
        passed: bool,
        status: str = "",
        needs_update: bool | None = None,
    ) -> None:
        with self.db.session() as db:
            row = db.get(RecordingRow, recording_id)
            if row is None:
                return
            rec = self._to_model(row)
            if passed:
                rec.stats.success_count += 1
            else:
                rec.stats.failure_count += 1
            rec.stats.last_replay_status = status or ("PASS" if passed else "FAIL")
            rec.stats.last_replay_at = datetime.now().isoformat(timespec="seconds")
            if needs_update is not None:
                rec.needs_update = needs_update
            row.json = rec.model_dump_json()
            db.commit()
