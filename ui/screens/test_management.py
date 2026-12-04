"""Phase 4 PySide6 screens: Test Cases, Test Suites, Test Data & Credentials, and Reports."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings, REPORTS_DIR
from core.agent.orchestrator import AgentOrchestrator
from core.credentials.manager import CredentialManager
from core.models import ExecutionReport, Recording
from core.recording.exporters import export_playwright_python, export_recording_json
from database.repositories.db import DatabaseManager
from reporting.exporters.exporter import ReportExporter
from services.datasets.service import DatasetService
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService
from ui.components.widgets import make_card


class ViewStepsDialog(QDialog):
    """View, edit/reorder/delete steps, and export a Recording as Playwright .py or JSON."""

    def __init__(self, rec: Recording, rec_svc: RecordingService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rec = rec.model_copy(deep=True)
        self.rec_svc = rec_svc
        self.setWindowTitle(f"Recording v{rec.version} Steps ({rec.source})")
        self.resize(780, 460)

        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Action", "Target Label", "Value (Placeholders)", "Wait"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table)

        btn_row = QHBoxLayout()
        for label, cb in [
            ("Move Up", self._move_up),
            ("Move Down", self._move_down),
            ("Edit Value", self._edit_value),
            ("Delete Step", self._delete_step),
            ("Export Playwright .py", self._export_py),
            ("Export JSON", self._export_json),
        ]:
            b = QPushButton(label)
            b.setObjectName("SecondaryButton")
            b.clicked.connect(cb)
            btn_row.addWidget(b)
        save_b = QPushButton("Save Changes")
        save_b.setObjectName("PrimaryButton")
        save_b.clicked.connect(self._save)
        btn_row.addWidget(save_b)
        lay.addLayout(btn_row)
        self._populate()

    def _populate(self) -> None:
        self.table.setRowCount(0)
        for idx, s in enumerate(self.rec.steps):
            s.index = idx + 1
            r = self.table.rowCount()
            self.table.insertRow(r)
            target = (
                s.element_fingerprint.get("accessible_name")
                or s.element_fingerprint.get("label")
                or s.element_fingerprint.get("text")
                or (s.locators[0].value if s.locators else "")
            )
            self.table.setItem(r, 0, QTableWidgetItem(str(s.index)))
            self.table.setItem(r, 1, QTableWidgetItem(s.action))
            self.table.setItem(r, 2, QTableWidgetItem(str(target)))
            self.table.setItem(r, 3, QTableWidgetItem(s.value))
            self.table.setItem(r, 4, QTableWidgetItem(s.wait_after))

    def _move_up(self) -> None:
        r = self.table.currentRow()
        if r > 0:
            self.rec.steps[r - 1], self.rec.steps[r] = self.rec.steps[r], self.rec.steps[r - 1]
            self._populate()
            self.table.setCurrentCell(r - 1, 0)

    def _move_down(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rec.steps) - 1:
            self.rec.steps[r + 1], self.rec.steps[r] = self.rec.steps[r], self.rec.steps[r + 1]
            self._populate()
            self.table.setCurrentCell(r + 1, 0)

    def _edit_value(self) -> None:
        r = self.table.currentRow()
        if not (0 <= r < len(self.rec.steps)):
            return
        cur = self.rec.steps[r].value
        val, ok = QInputDialog.getText(self, "Edit Step Value", "Value or {{PLACEHOLDER}}:", text=cur)
        if ok:
            self.rec.steps[r].value = val
            self._populate()

    def _delete_step(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rec.steps):
            self.rec.steps.pop(r)
            self._populate()

    def _save(self) -> None:
        if self.rec.id is not None:
            try:
                self.rec_svc.update_recording(self.rec.id, self.rec)
            except ValueError as exc:
                QMessageBox.warning(self, "Rejected", str(exc))
                return
        self.accept()

    def _export_py(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Playwright Python", "replay_test.py", "Python (*.py)")
        if path:
            Path(path).write_text(export_playwright_python(self.rec), encoding="utf-8")
            QMessageBox.information(self, "Exported", f"Saved Playwright script to:\n{path}")

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Recording JSON", "recording.json", "JSON (*.json)")
        if path:
            Path(path).write_text(export_recording_json(self.rec), encoding="utf-8")
            QMessageBox.information(self, "Exported", f"Saved Recording JSON to:\n{path}")


class TestCasesScreen(QWidget):
    """Create, edit, duplicate, delete, and manage Recordings for Test Cases."""

    def __init__(
        self,
        db: DatabaseManager,
        on_load_in_runner: Callable[[int, str, str, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.svc = TestCaseService(db)
        self.rec_svc = RecordingService(db)
        self.on_load_in_runner = on_load_in_runner
        self._cases = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)

        title = QLabel("Test Case Management")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        cols = QHBoxLayout()
        left_card, left_lay = make_card("Saved Test Cases")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ID", "Name", "Module", "Ver", "Recording"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.currentCellChanged.connect(self._on_select)
        left_lay.addWidget(self.table)

        btn_row = QHBoxLayout()
        dup_btn = QPushButton("Duplicate")
        dup_btn.setObjectName("SecondaryButton")
        dup_btn.clicked.connect(self._duplicate)
        del_btn = QPushButton("Delete")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete)
        run_btn = QPushButton("Load in AI Testing")
        run_btn.setObjectName("PrimaryButton")
        run_btn.clicked.connect(self._load_in_runner)
        btn_row.addWidget(dup_btn)
        btn_row.addWidget(del_btn)
        btn_row.addWidget(run_btn)
        left_lay.addLayout(btn_row)

        rec_row = QHBoxLayout()
        for lbl, cb in [
            ("View Steps", self._view_steps),
            ("Delete Recording", self._delete_recording),
            ("Activate Version", self._activate_version),
        ]:
            b = QPushButton(lbl)
            b.setObjectName("SecondaryButton")
            b.clicked.connect(cb)
            rec_row.addWidget(b)
        left_lay.addLayout(rec_row)
        cols.addWidget(left_card, stretch=1)

        right_card, right_lay = make_card("Create / Edit Test Case")
        self.name_in = QLineEdit()
        self.module_in = QLineEdit("General")
        self.url_in = QLineEdit()
        self.priority_in = QComboBox()
        self.priority_in.addItems(["High", "Medium", "Low"])
        self.expected_in = QLineEdit()
        self.inst_in = QTextEdit()
        self.inst_in.setMaximumHeight(90)

        for lbl, w in [
            ("Name", self.name_in),
            ("Module", self.module_in),
            ("Target URL", self.url_in),
            ("Priority", self.priority_in),
            ("Expected Result(s) (| separated)", self.expected_in),
            ("Natural Language Instruction", self.inst_in),
        ]:
            right_lay.addWidget(QLabel(lbl))
            right_lay.addWidget(w)

        save_row = QHBoxLayout()
        new_btn = QPushButton("Save as New")
        new_btn.setObjectName("PrimaryButton")
        new_btn.clicked.connect(self._create)
        upd_btn = QPushButton("Update Selected")
        upd_btn.setObjectName("SecondaryButton")
        upd_btn.clicked.connect(self._update)
        save_row.addWidget(new_btn)
        save_row.addWidget(upd_btn)
        right_lay.addLayout(save_row)
        cols.addWidget(right_card, stretch=1)

        root.addLayout(cols, stretch=1)
        self.refresh()

    def refresh(self) -> None:
        self._cases = self.svc.list_all()
        self.table.setRowCount(0)
        for tc in self._cases:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(tc.id)))
            self.table.setItem(r, 1, QTableWidgetItem(tc.name))
            self.table.setItem(r, 2, QTableWidgetItem(tc.module))
            self.table.setItem(r, 3, QTableWidgetItem(f"v{tc.version}"))
            rec = self.rec_svc.get_active(tc.id)
            rec_txt = "none" if rec is None else (f"v{rec.version} (needs update)" if rec.needs_update else f"v{rec.version}")
            self.table.setItem(r, 4, QTableWidgetItem(rec_txt))

    def _on_select(self, row: int, *_: int) -> None:
        if 0 <= row < len(self._cases):
            tc = self._cases[row]
            self.name_in.setText(tc.name)
            self.module_in.setText(tc.module)
            self.url_in.setText(tc.url)
            self.priority_in.setCurrentText(tc.priority)
            self.expected_in.setText(tc.expected_results)
            self.inst_in.setPlainText(tc.instruction)

    def _create(self) -> None:
        if not self.name_in.text().strip() or not self.inst_in.toPlainText().strip():
            QMessageBox.warning(self, "Missing Input", "Enter Name and Instruction.")
            return
        self.svc.create(
            name=self.name_in.text(),
            instruction=self.inst_in.toPlainText(),
            expected_results=self.expected_in.text(),
            url=self.url_in.text(),
            module=self.module_in.text(),
            priority=self.priority_in.currentText(),
        )
        self.refresh()

    def _update(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._cases)):
            return
        tc = self._cases[row]
        self.svc.update(
            tc.id,
            name=self.name_in.text(),
            instruction=self.inst_in.toPlainText(),
            expected_results=self.expected_in.text(),
            url=self.url_in.text(),
            module=self.module_in.text(),
            priority=self.priority_in.currentText(),
        )
        self.refresh()

    def _duplicate(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._cases):
            self.svc.duplicate(self._cases[row].id)
            self.refresh()

    def _delete(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._cases):
            self.svc.delete(self._cases[row].id)
            self.refresh()

    def _load_in_runner(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self._cases) and self.on_load_in_runner:
            tc = self._cases[row]
            self.on_load_in_runner(tc.id, tc.url, tc.instruction, tc.expected_results)

    def _view_steps(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._cases)):
            return
        rec = self.rec_svc.get_active(self._cases[row].id)
        if rec is None:
            QMessageBox.information(self, "No Recording", "This test case has no active recording yet.")
            return
        ViewStepsDialog(rec, self.rec_svc, self).exec()
        self.refresh()

    def _delete_recording(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._cases)):
            return
        rec = self.rec_svc.get_active(self._cases[row].id)
        if rec and rec.id is not None:
            self.rec_svc.delete(rec.id)
            self.refresh()

    def _activate_version(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._cases)):
            return
        versions = self.rec_svc.list(self._cases[row].id)
        if not versions:
            QMessageBox.information(self, "No Versions", "No recordings found for this test case.")
            return
        items = [f"id={r.id} v{r.version} ({r.source}){' [active]' if act else ''}" for r, act in versions]
        choice, ok = QInputDialog.getItem(self, "Activate Recording Version", "Version:", items, 0, False)
        if ok and choice:
            rec_id = int(choice.split()[0].split("=")[1])
            self.rec_svc.activate(rec_id)
            self.refresh()


class _SuiteSignals(QObject):
    case_done = Signal(str)
    finished = Signal(str)


class TestSuitesScreen(QWidget):
    """Group Test Cases into Test Suites."""

    def __init__(
        self,
        db: DatabaseManager,
        parent: QWidget | None = None,
        settings: AppSettings | None = None,
        on_run_finished: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings or AppSettings()
        self.on_run_finished = on_run_finished
        self.tc_svc = TestCaseService(db)
        self.suite_svc = TestSuiteService(db)
        self.ds_svc = DatasetService(db)
        self.cred_mgr = CredentialManager(db)
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._suite_ids: list[int] = []
        self._signals = _SuiteSignals()
        self._signals.case_done.connect(self._on_case_done)
        self._signals.finished.connect(self._on_suite_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)

        title = QLabel("Test Suite Management")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        cols = QHBoxLayout()
        left_card, left_lay = make_card("Saved Suites")
        self.suite_list = QListWidget()
        left_lay.addWidget(self.suite_list)
        ref_btn = QPushButton("Refresh Suites")
        ref_btn.setObjectName("SecondaryButton")
        ref_btn.clicked.connect(self.refresh)
        left_lay.addWidget(ref_btn)

        # ---- Run options (suites can now be executed from the UI)
        left_lay.addWidget(QLabel("Run selected suite"))
        self.run_cred_combo = QComboBox()
        self.run_ds_combo = QComboBox()
        self.run_hosts = QLineEdit()
        self.run_hosts.setPlaceholderText("Extra allowed hosts, comma separated (e.g. qa.mycompany.com)")
        self.run_url = QLineEdit()
        self.run_url.setPlaceholderText("Default URL for cases that have none")
        self.run_headless = QCheckBox("Headless")
        left_lay.addWidget(QLabel("Credential (keyring):"))
        left_lay.addWidget(self.run_cred_combo)
        left_lay.addWidget(QLabel("Dataset (run each case once per row):"))
        left_lay.addWidget(self.run_ds_combo)
        left_lay.addWidget(self.run_url)
        left_lay.addWidget(self.run_hosts)
        left_lay.addWidget(self.run_headless)
        run_row = QHBoxLayout()
        self.run_mode_combo = QComboBox()
        self.run_mode_combo.addItems(["auto", "ai", "replay"])
        self.run_btn = QPushButton("Run Suite")
        self.run_btn.setObjectName("PrimaryButton")
        self.run_btn.clicked.connect(self._run_suite)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_suite)
        run_row.addWidget(self.run_mode_combo, stretch=1)
        run_row.addWidget(self.run_btn, stretch=2)
        run_row.addWidget(self.stop_btn, stretch=1)
        left_lay.addLayout(run_row)
        self.run_log = QTextEdit()
        self.run_log.setReadOnly(True)
        self.run_log.setMaximumHeight(110)
        left_lay.addWidget(self.run_log)
        cols.addWidget(left_card, stretch=1)

        right_card, right_lay = make_card("Create Suite")
        self.suite_name = QLineEdit()
        self.suite_name.setPlaceholderText("e.g. Smoke Suite")
        self.stop_fail_chk = QCheckBox("Stop on Failure")
        self.cases_list = QListWidget()
        self.cases_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)

        right_lay.addWidget(QLabel("Suite Name"))
        right_lay.addWidget(self.suite_name)
        right_lay.addWidget(self.stop_fail_chk)
        right_lay.addWidget(QLabel("Select Test Cases (Ctrl+Click for multiple)"))
        right_lay.addWidget(self.cases_list)

        create_btn = QPushButton("Create Test Suite")
        create_btn.setObjectName("PrimaryButton")
        create_btn.clicked.connect(self._create_suite)
        right_lay.addWidget(create_btn)
        cols.addWidget(right_card, stretch=1)

        root.addLayout(cols, stretch=1)
        self.refresh()

    def refresh(self) -> None:
        self.suite_list.clear()
        self._suite_ids = []
        for s in self.suite_svc.list_suites():
            cases = self.suite_svc.get_suite_cases(s.id)
            self._suite_ids.append(s.id)
            self.suite_list.addItem(f"{s.name} ({len(cases)} cases, stop_on_failure={s.stop_on_failure})")
        self.run_cred_combo.clear()
        self.run_cred_combo.addItem("(none)", "")
        try:
            for c in self.cred_mgr.list_aliases():
                self.run_cred_combo.addItem(c.alias, c.alias)
        except Exception:  # noqa: BLE001
            pass
        self.run_ds_combo.clear()
        self.run_ds_combo.addItem("(no dataset)", None)
        for ds in self.ds_svc.list_datasets():
            self.run_ds_combo.addItem(ds.name, ds)
        self.cases_list.clear()
        for tc in self.tc_svc.list_all():
            item = QListWidgetItem(f"{tc.id}: {tc.name}")
            item.setData(256, tc.id)
            self.cases_list.addItem(item)

    # ------------------------------------------------------------------ run
    def _run_suite(self) -> None:
        row = self.suite_list.currentRow()
        if row < 0 or row >= len(self._suite_ids):
            QMessageBox.warning(self, "No suite", "Select a suite in the list first.")
            return
        if self._worker is not None and self._worker.is_alive():
            return
        suite_id = self._suite_ids[row]
        run_settings = AppSettings(
            ollama=self.settings.ollama.model_copy(), execution=self.settings.execution.model_copy()
        )
        run_settings.execution.headless = self.run_headless.isChecked()
        extra = [h.strip() for h in self.run_hosts.text().split(",") if h.strip()]
        run_settings.execution.allowed_hosts = list(dict.fromkeys(run_settings.execution.allowed_hosts + extra))
        default_url = self.run_url.text().strip()
        secrets: dict[str, str] = {}
        alias = self.run_cred_combo.currentData() or ""
        if alias:
            try:
                secrets = self.cred_mgr.get_secrets_for_alias(alias)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Credential error", str(exc))
                return
        ds = self.run_ds_combo.currentData()
        rows = self.ds_svc.get_rows(ds) if ds is not None else None

        self._stop_event.clear()
        self.run_log.clear()
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        suite_mode = self.run_mode_combo.currentText()

        def worker() -> None:
            try:
                orch = AgentOrchestrator(settings=run_settings)
                reports = self.suite_svc.run_suite(
                    suite_id,
                    orch,
                    default_url=default_url,
                    secrets=secrets,
                    dataset_rows=rows,
                    stop_event=self._stop_event,
                    mode=suite_mode,  # type: ignore[arg-type]
                    on_case_done=lambda tc, rep: self._signals.case_done.emit(
                        f"{tc.name} [{rep.mode}]: {rep.status.value} - {rep.summary}"
                    ),
                )
                passed = sum(1 for r in reports if r.status.value == "PASS")
                self._signals.finished.emit(f"Suite finished: {passed}/{len(reports)} passed")
            except Exception as exc:  # noqa: BLE001
                self._signals.finished.emit(f"Suite error: {exc}")

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _stop_suite(self) -> None:
        self._stop_event.set()
        self.run_log.append("Stopping after the current case...")

    def _on_case_done(self, text: str) -> None:
        self.run_log.append(text)

    def _on_suite_finished(self, text: str) -> None:
        self.run_log.append(text)
        self.run_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self.on_run_finished:
            self.on_run_finished()

    def _create_suite(self) -> None:
        name = self.suite_name.text().strip()
        ids = [item.data(256) for item in self.cases_list.selectedItems()]
        if not name or not ids:
            QMessageBox.warning(self, "Missing Input", "Enter Suite Name and select at least one Test Case.")
            return
        self.suite_svc.create_suite(name, ids, stop_on_failure=self.stop_fail_chk.isChecked())
        self.suite_name.clear()
        self.refresh()


class TestDataScreen(QWidget):
    """Manage CSV/Excel/JSON datasets and Windows Keyring credentials."""

    def __init__(self, db: DatabaseManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ds_svc = DatasetService(db)
        self.cred_mgr = CredentialManager(db)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)

        title = QLabel("Test Data & Secure Credentials")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        cols = QHBoxLayout()
        ds_card, ds_lay = make_card("Datasets (CSV / Excel / JSON)")
        self.ds_list = QListWidget()
        ds_lay.addWidget(self.ds_list)
        imp_btn = QPushButton("Import Dataset File...")
        imp_btn.setObjectName("PrimaryButton")
        imp_btn.clicked.connect(self._import_dataset)
        ds_lay.addWidget(imp_btn)
        cols.addWidget(ds_card, stretch=1)

        cred_card, cred_lay = make_card("Secure Credentials (OS Keyring)")
        self.cred_list = QListWidget()
        cred_lay.addWidget(self.cred_list)
        self.alias_in = QLineEdit()
        self.alias_in.setPlaceholderText("Alias (e.g. HMS_QA)")
        self.user_in = QLineEdit()
        self.user_in.setPlaceholderText("Username")
        self.pass_in = QLineEdit()
        self.pass_in.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_in.setPlaceholderText("Password (stored in Windows Credential Manager)")
        cred_lay.addWidget(self.alias_in)
        cred_lay.addWidget(self.user_in)
        cred_lay.addWidget(self.pass_in)
        save_cred_btn = QPushButton("Save Credential")
        save_cred_btn.setObjectName("PrimaryButton")
        save_cred_btn.clicked.connect(self._save_cred)
        cred_lay.addWidget(save_cred_btn)
        cols.addWidget(cred_card, stretch=1)

        root.addLayout(cols, stretch=1)
        self.refresh()

    def refresh(self) -> None:
        self.ds_list.clear()
        for ds in self.ds_svc.list_datasets():
            rows = self.ds_svc.get_rows(ds)
            self.ds_list.addItem(f"{ds.name} [{ds.source_type}] — {len(rows)} rows")
        self.cred_list.clear()
        for c in self.cred_mgr.list_aliases():
            self.cred_list.addItem(f"{c.alias} (user: {c.username}, secret: ***)")

    def _import_dataset(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Import Dataset", "", "Datasets (*.csv *.xlsx *.json)"
        )
        if not path_str:
            return
        path = Path(path_str)
        src_type, rows = self.ds_svc.parse_file(path)
        self.ds_svc.save_dataset(path.stem, src_type, rows)
        self.refresh()
        QMessageBox.information(self, "Imported", f"Imported {len(rows)} rows from {path.name}.")

    def _save_cred(self) -> None:
        alias = self.alias_in.text().strip()
        if not alias:
            return
        self.cred_mgr.set_credential(alias, self.user_in.text().strip(), self.pass_in.text())
        self.alias_in.clear()
        self.user_in.clear()
        self.pass_in.clear()
        self.refresh()


class ReportsScreen(QWidget):
    """Export execution reports to HTML, PDF, Excel, and JSON."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.exporter = ReportExporter()
        self._paths: list[Path] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)

        title = QLabel("Reports & Exports")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        card, lay = make_card("Available Execution Reports")
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Run ID", "Mode", "Status", "Objective", "Healed", "Duration"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table)

        btn_row = QHBoxLayout()
        for fmt in ("HTML", "PDF", "Excel"):
            b = QPushButton(f"Export {fmt}")
            b.setObjectName("PrimaryButton" if fmt == "HTML" else "SecondaryButton")
            b.clicked.connect(lambda _=False, f=fmt: self._export(f))
            btn_row.addWidget(b)
        ref_btn = QPushButton("Refresh")
        ref_btn.setObjectName("SecondaryButton")
        ref_btn.clicked.connect(self.refresh)
        btn_row.addWidget(ref_btn)
        lay.addLayout(btn_row)

        root.addWidget(card, stretch=1)
        self.refresh()

    def refresh(self) -> None:
        self._paths = []
        self.table.setRowCount(0)
        if not REPORTS_DIR.exists():
            return
        for p in sorted(REPORTS_DIR.glob("report_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            self._paths.append(p)
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(data.get("run_id", ""))))
            self.table.setItem(r, 1, QTableWidgetItem(str(data.get("mode", "ai"))))
            self.table.setItem(r, 2, QTableWidgetItem(str(data.get("status", ""))))
            self.table.setItem(r, 3, QTableWidgetItem(str(data.get("objective", ""))[:80]))
            self.table.setItem(r, 4, QTableWidgetItem(str(data.get("healed_steps", []))))
            self.table.setItem(r, 5, QTableWidgetItem(f"{data.get('duration_seconds', 0)}s"))

    def _export(self, fmt: str) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._paths)):
            QMessageBox.warning(self, "Select Report", "Select an execution row first.")
            return
        rep = ExecutionReport.model_validate_json(self._paths[row].read_text(encoding="utf-8"))
        if fmt == "HTML":
            out = self.exporter.export_html(rep)
        elif fmt == "PDF":
            out = self.exporter.export_pdf(rep)
        else:
            out = self.exporter.export_excel(rep)
        QMessageBox.information(self, "Exported", f"Saved {fmt} report to:\n{out}")
