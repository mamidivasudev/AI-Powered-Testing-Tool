"""Local test execution scheduling service (Milestone 8)."""

from __future__ import annotations

from datetime import datetime, timedelta

from database.models.entities import ScheduleRow
from database.repositories.db import DatabaseManager


class ScheduleService:
    """Manages local suite schedules (active while desktop app or CLI runner is running)."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def compute_next_run(cadence: str, from_dt: datetime | None = None) -> str:
        base = from_dt or datetime.now()
        if cadence == "once":
            return base.isoformat(timespec="seconds")
        if cadence == "weekly":
            return (base + timedelta(days=7)).isoformat(timespec="seconds")
        return (base + timedelta(days=1)).isoformat(timespec="seconds")

    def create_schedule(
        self,
        name: str,
        suite_id: int,
        cadence: str = "daily",
        environment_name: str = "Local",
        headless: bool = True,
    ) -> ScheduleRow:
        with self.db.session() as db:
            row = ScheduleRow(
                name=name.strip(),
                suite_id=suite_id,
                cadence=cadence,
                environment_name=environment_name,
                headless=headless,
                next_run_at=self.compute_next_run(cadence),
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return row

    def list_schedules(self) -> list[ScheduleRow]:
        with self.db.session() as db:
            return db.query(ScheduleRow).order_by(ScheduleRow.id.desc()).all()

    def mark_executed(self, schedule_id: int, status: str) -> ScheduleRow:
        now = datetime.now()
        with self.db.session() as db:
            row = db.get(ScheduleRow, schedule_id)
            if row is None:
                raise ValueError(f"Schedule {schedule_id} not found")
            row.last_run_at = now.isoformat(timespec="seconds")
            row.last_status = status
            if row.cadence == "once":
                row.enabled = False
                row.next_run_at = ""
            else:
                row.next_run_at = self.compute_next_run(row.cadence, from_dt=now)
            db.commit()
            db.refresh(row)
            return row
