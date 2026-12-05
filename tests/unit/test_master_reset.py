"""Unit tests for MasterResetService and MasterResetDialog (PIN: 1851421)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from core.models import ExecutionReport, ExecutionStatus
from database.repositories.db import DatabaseManager
from services.backup.reset import MASTER_RESET_PIN, MasterResetService, RESET_CATEGORIES
from services.datasets.service import DatasetService
from services.test_cases.service import TestCaseService
from ui.screens.settings import MasterResetDialog


def test_master_reset_pin_and_selective_categories(tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    storage.mkdir()
    db = DatabaseManager(db_path=storage / "recordonce.db")
    tc = TestCaseService(db).create(name="Case1", instruction="Open", expected_results="OK")
    DatasetService(db).save_dataset("ds1", "json", [{"a": 1}])
    db.save_execution_report(
        ExecutionReport(run_id="r1", objective="x", url="http://x", status=ExecutionStatus.PASS, started_at="2026-12-05T10:00:00"),
        test_case_id=tc.id,
    )

    svc = MasterResetService(db, storage_dir=storage)
    with pytest.raises(ValueError, match="Invalid Master Reset PIN"):
        svc.reset(["executions"], pin="000000")

    # Data must still exist after failed PIN
    assert len(db.list_runs()) == 1
    assert len(TestCaseService(db).list_all()) == 1

    # Selective reset with require_pin=False works when PIN toggle is off
    svc.reset(["executions"], require_pin=False)
    assert len(db.list_runs()) == 0
    assert len(TestCaseService(db).list_all()) == 1
    assert len(DatasetService(db).list_datasets()) == 1

    # Reset remaining categories including projects
    svc.reset(["test_cases", "datasets", "projects"], pin=MASTER_RESET_PIN)
    assert len(TestCaseService(db).list_all()) == 0
    assert len(DatasetService(db).list_datasets()) == 0
    assert (storage / "projects.json").exists()


def test_master_reset_dialog_select_all_default(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _ = QApplication.instance() or QApplication([])
    db = DatabaseManager(db_path=tmp_path / "dlg.db")
    dlg = MasterResetDialog(db)
    try:
        assert dlg.select_all_chk.isChecked() is True
        assert len(dlg._cat_checks) == len(RESET_CATEGORIES)
        assert all(c.isChecked() for c in dlg._cat_checks.values())

        dlg.select_all_chk.setChecked(False)
        assert all(not c.isChecked() for c in dlg._cat_checks.values())

        dlg.select_all_chk.setChecked(True)
        assert all(c.isChecked() for c in dlg._cat_checks.values())
    finally:
        dlg.close()
