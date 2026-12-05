"""Phase 4 PySide6 screens: Test Cases, Test Suites, Test Data & Credentials, and Reports."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QSize, Qt, Signal

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings, REPORTS_DIR
from core.agent.orchestrator import AgentOrchestrator
from core.credentials.manager import CredentialManager
from core.models import AssertionSpec, AssertionType, ExecutionReport, Recording
from core.recording.exporters import export_playwright_python, export_recording_json
from database.repositories.db import DatabaseManager
from reporting.exporters.exporter import ReportExporter
from services.datasets.service import DatasetService
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService
from services.test_suites.service import TestSuiteService
from ui.components.widgets import (
    make_card,
    make_icon_input,
    make_kpi_card,
    make_page_header,
    make_status_pill,
)
from ui.themes.icons import svg_icon, svg_pixmap


class AssertionEditDialog(QDialog):
    """Add or edit a deterministic AssertionSpec bound to a step or final outcome."""

    def __init__(
        self,
        steps: list[Any],
        spec: AssertionSpec | None = None,
        default_id: str = "A1",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Assertion" if spec else "Add Assertion")
        self.setMinimumWidth(460)
        self._base = spec

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.id_in = QLineEdit(spec.assertion_id if spec else default_id)
        self.type_combo = QComboBox()
        for at in AssertionType:
            self.type_combo.addItem(at.value, at)
        if spec:
            idx = self.type_combo.findData(spec.assertion_type)
            if idx >= 0:
                self.type_combo.setCurrentIndex(idx)

        self.target_in = QLineEdit(spec.target_locator or "" if spec else "")
        self.target_in.setPlaceholderText("Optional CSS/Playwright locator (blank = page body)")
        self.expected_in = QLineEdit(spec.expected_value if spec else "")
        self.expected_in.setPlaceholderText("Expected text, URL, regex, or input value")

        self.attach_combo = QComboBox()
        self.attach_combo.addItem("Final (After All Steps)", None)
        for s in steps:
            self.attach_combo.addItem(f"After Step {s.index}: {s.action}", s.step_id)
        if spec and spec.step_id:
            sidx = self.attach_combo.findData(spec.step_id)
            if sidx >= 0:
                self.attach_combo.setCurrentIndex(sidx)

        self.hard_chk = QCheckBox("Hard Assertion (stop immediately on failure)")
        self.hard_chk.setChecked(spec.hard if spec else True)
        self.enabled_chk = QCheckBox("Enabled")
        self.enabled_chk.setChecked(spec.enabled if spec else True)
        self.case_chk = QCheckBox("Case Sensitive")
        self.case_chk.setChecked(spec.case_sensitive if spec else True)

        self.wait_spin = QSpinBox()
        self.wait_spin.setRange(0, 10000)
        self.wait_spin.setSingleStep(100)
        self.wait_spin.setValue(spec.observation_wait_ms if spec else 400)

        form.addRow("Assertion ID", self.id_in)
        form.addRow("Type", self.type_combo)
        form.addRow("Expected Value", self.expected_in)
        form.addRow("Target Locator", self.target_in)
        form.addRow("When to Verify", self.attach_combo)
        form.addRow("Absence Wait (ms)", self.wait_spin)
        form.addRow("", self.hard_chk)
        form.addRow("", self.enabled_chk)
        form.addRow("", self.case_chk)
        lay.addLayout(form)

        row = QHBoxLayout()
        ok_b = QPushButton("Save Assertion")
        ok_b.setObjectName("PrimaryButton")
        ok_b.clicked.connect(self.accept)
        cancel_b = QPushButton("Cancel")
        cancel_b.setObjectName("SecondaryButton")
        cancel_b.clicked.connect(self.reject)
        row.addStretch()
        row.addWidget(cancel_b)
        row.addWidget(ok_b)
        lay.addLayout(row)

    def to_spec(self) -> AssertionSpec:
        return AssertionSpec(
            assertion_id=self.id_in.text().strip() or "A1",
            assertion_type=self.type_combo.currentData(),
            target_locator=self.target_in.text().strip() or None,
            expected_value=self.expected_in.text(),
            case_sensitive=self.case_chk.isChecked(),
            enabled=self.enabled_chk.isChecked(),
            hard=self.hard_chk.isChecked(),
            step_id=self.attach_combo.currentData(),
            observation_wait_ms=self.wait_spin.value(),
        )


class ViewStepsDialog(QDialog):
    """View, edit/reorder/delete steps & assertions, and export a Recording as Playwright .py or JSON."""

    def __init__(self, rec: Recording, rec_svc: RecordingService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rec = rec.model_copy(deep=True)
        self.rec_svc = rec_svc
        self.setWindowTitle(f"Recording v{rec.version} Editor ({rec.source})")
        self.resize(860, 520)

        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()

        # Tab 1: Steps
        steps_tab = QWidget()
        s_lay = QVBoxLayout(steps_tab)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Action", "Target Label", "Value (Placeholders)", "Wait"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        s_lay.addWidget(self.table)

        step_btns = QHBoxLayout()
        for label, cb in [
            ("Move Up", self._move_up),
            ("Move Down", self._move_down),
            ("Edit Value", self._edit_value),
            ("Delete Step", self._delete_step),
        ]:
            b = QPushButton(label)
            b.setObjectName("SecondaryButton")
            b.clicked.connect(cb)
            step_btns.addWidget(b)
        s_lay.addLayout(step_btns)
        self.tabs.addTab(steps_tab, "Steps")

        # Tab 2: Assertions
        assert_tab = QWidget()
        a_lay = QVBoxLayout(assert_tab)
        self.assert_table = QTableWidget(0, 7)
        self.assert_table.setHorizontalHeaderLabels(
            ["ID", "Enabled", "Type", "Expected Value", "Target Locator", "Timing", "Mode"]
        )
        self.assert_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.assert_table.verticalHeader().setVisible(False)
        a_lay.addWidget(self.assert_table)

        assert_btns = QHBoxLayout()
        for label, cb in [
            ("Add Assertion", self._add_assertion),
            ("Edit Assertion", self._edit_assertion),
            ("Duplicate", self._dup_assertion),
            ("Toggle Enable", self._toggle_assertion),
            ("Delete", self._delete_assertion),
        ]:
            b = QPushButton(label)
            b.setObjectName("OutlinePurpleButton" if label == "Add Assertion" else "SecondaryButton")
            b.clicked.connect(cb)
            assert_btns.addWidget(b)
        a_lay.addLayout(assert_btns)
        self.tabs.addTab(assert_tab, "Assertions")

        lay.addWidget(self.tabs)

        btn_row = QHBoxLayout()
        for label, cb in [
            ("Export Playwright .py", self._export_py),
            ("Export JSON", self._export_json),
        ]:
            b = QPushButton(label)
            b.setObjectName("SecondaryButton")
            b.clicked.connect(cb)
            btn_row.addWidget(b)
        btn_row.addStretch()
        save_b = QPushButton("Save Changes")
        save_b.setObjectName("PrimaryButton")
        save_b.clicked.connect(self._save)
        btn_row.addWidget(save_b)
        lay.addLayout(btn_row)
        self._populate()
        self._populate_assertions()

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

    def _populate_assertions(self) -> None:
        step_map = {s.step_id: f"After Step {s.index}" for s in self.rec.steps}
        self.assert_table.setRowCount(0)
        for sp in self.rec.assertions:
            r = self.assert_table.rowCount()
            self.assert_table.insertRow(r)
            timing = step_map.get(sp.step_id or "", f"After Step {sp.step_index}" if sp.step_index else "Final")
            self.assert_table.setItem(r, 0, QTableWidgetItem(sp.assertion_id))
            self.assert_table.setItem(r, 1, QTableWidgetItem("Yes" if sp.enabled else "No"))
            self.assert_table.setItem(r, 2, QTableWidgetItem(sp.assertion_type.value))
            self.assert_table.setItem(r, 3, QTableWidgetItem(sp.expected_value))
            self.assert_table.setItem(r, 4, QTableWidgetItem(sp.target_locator or "(body)"))
            self.assert_table.setItem(r, 5, QTableWidgetItem(timing))
            self.assert_table.setItem(r, 6, QTableWidgetItem("Hard" if sp.hard else "Soft"))

    def _add_assertion(self) -> None:
        dlg = AssertionEditDialog(self.rec.steps, default_id=f"A{len(self.rec.assertions) + 1}", parent=self)
        if dlg.exec():
            self.rec.assertions.append(dlg.to_spec())
            self._populate_assertions()

    def _edit_assertion(self) -> None:
        r = self.assert_table.currentRow()
        if not (0 <= r < len(self.rec.assertions)):
            return
        dlg = AssertionEditDialog(self.rec.steps, spec=self.rec.assertions[r], parent=self)
        if dlg.exec():
            self.rec.assertions[r] = dlg.to_spec()
            self._populate_assertions()

    def _dup_assertion(self) -> None:
        r = self.assert_table.currentRow()
        if 0 <= r < len(self.rec.assertions):
            cp = self.rec.assertions[r].model_copy(deep=True)
            cp.assertion_id = f"A{len(self.rec.assertions) + 1}"
            self.rec.assertions.append(cp)
            self._populate_assertions()

    def _toggle_assertion(self) -> None:
        r = self.assert_table.currentRow()
        if 0 <= r < len(self.rec.assertions):
            self.rec.assertions[r].enabled = not self.rec.assertions[r].enabled
            self._populate_assertions()

    def _delete_assertion(self) -> None:
        r = self.assert_table.currentRow()
        if 0 <= r < len(self.rec.assertions):
            self.rec.assertions.pop(r)
            self._populate_assertions()

    def _move_up(self) -> None:
        r = self.table.currentRow()
        if r > 0:
            self.rec.steps[r - 1], self.rec.steps[r] = self.rec.steps[r], self.rec.steps[r - 1]
            self._populate()
            self._populate_assertions()
            self.table.setCurrentCell(r - 1, 0)

    def _move_down(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rec.steps) - 1:
            self.rec.steps[r + 1], self.rec.steps[r] = self.rec.steps[r], self.rec.steps[r + 1]
            self._populate()
            self._populate_assertions()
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
            self._populate_assertions()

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
        self._filtered_cases = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        root.addLayout(
            make_page_header(
                "Test Case Management",
                "Create, edit, organize and manage automated test cases",
                "test_cases",
            )
        )

        cols = QHBoxLayout()
        cols.setSpacing(12)
        left_card, left_lay = make_card("Saved Test Cases", icon_name="list")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search test cases...")
        self.search_input.textChanged.connect(self._apply_filter)
        left_lay.addWidget(make_icon_input(self.search_input, "search"))

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ID", "Name", "Module", "Ver", "Recording"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(self._on_select)
        left_lay.addWidget(self.table)

        btn_row = QHBoxLayout()
        dup_btn = QPushButton(" Duplicate")
        dup_btn.setObjectName("SecondaryButton")
        dup_btn.setIcon(svg_icon("copy", "#e2e8f0", 14))
        dup_btn.clicked.connect(self._duplicate)
        del_btn = QPushButton(" Delete")
        del_btn.setObjectName("DangerButton")
        del_btn.setIcon(svg_icon("trash", "#fecdd3", 14))
        del_btn.clicked.connect(self._delete)
        run_btn = QPushButton(" Load in AI Testing")
        run_btn.setObjectName("PrimaryButton")
        run_btn.setIcon(svg_icon("play", "#ffffff", 14))
        run_btn.clicked.connect(self._load_in_runner)
        btn_row.addWidget(dup_btn)
        btn_row.addWidget(del_btn)
        btn_row.addWidget(run_btn)
        left_lay.addLayout(btn_row)

        rec_row = QHBoxLayout()
        for lbl, ic, cb in [
            ("View Steps", "list", self._view_steps),
            ("Delete Recording", "trash", self._delete_recording),
            ("Activate Version", "check_circle", self._activate_version),
        ]:
            b = QPushButton(f" {lbl}")
            b.setObjectName("OutlinePurpleButton")
            b.setIcon(svg_icon(ic, "#ddd6fe", 14))
            b.clicked.connect(cb)
            rec_row.addWidget(b)
        left_lay.addLayout(rec_row)
        cols.addWidget(left_card, stretch=1)

        right_card, right_lay = make_card("Create / Edit Test Case", icon_name="edit")
        self.name_in = QLineEdit()
        self.name_in.setPlaceholderText("Enter test case name...")
        self.module_in = QLineEdit("General")
        self.url_in = QLineEdit()
        self.url_in.setPlaceholderText("https://app.example.com/path")
        self.priority_in = QComboBox()
        self.priority_in.addItems(["High", "Medium", "Low"])
        self.expected_in = QLineEdit()
        self.expected_in.setPlaceholderText("Expected text or assertion | separated")
        self.inst_in = QTextEdit()
        self.inst_in.setMaximumHeight(100)
        self.inst_in.setPlaceholderText("Describe the test steps in natural language...")

        for lbl, w, ic in [
            ("Name", make_icon_input(self.name_in, "tag"), None),
            ("Module", make_icon_input(self.module_in, "projects"), None),
            ("Target URL", make_icon_input(self.url_in, "globe"), None),
            ("Priority", make_icon_input(self.priority_in, "alert_circle"), None),
            ("Expected Result(s) (| separated)", make_icon_input(self.expected_in, "check_circle"), None),
        ]:
            fl = QLabel(lbl)
            fl.setObjectName("CardLabel")
            right_lay.addWidget(fl)
            right_lay.addWidget(w)

        inst_lbl = QLabel("Natural Language Instruction")
        inst_lbl.setObjectName("CardLabel")
        right_lay.addWidget(inst_lbl)
        right_lay.addWidget(self.inst_in)

        save_row = QHBoxLayout()
        new_btn = QPushButton(" Save as New")
        new_btn.setObjectName("PrimaryButton")
        new_btn.setIcon(svg_icon("plus", "#ffffff", 14))
        new_btn.clicked.connect(self._create)
        upd_btn = QPushButton(" Update Selected")
        upd_btn.setObjectName("SecondaryButton")
        upd_btn.setIcon(svg_icon("save", "#e2e8f0", 14))
        upd_btn.clicked.connect(self._update)
        save_row.addWidget(new_btn)
        save_row.addWidget(upd_btn)
        right_lay.addLayout(save_row)
        cols.addWidget(right_card, stretch=1)

        root.addLayout(cols, stretch=1)
        self.refresh()

    def refresh(self) -> None:
        self._cases = self.svc.list_all()
        self._apply_filter(self.search_input.text())

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()
        self._filtered_cases = [
            tc for tc in self._cases if not q or q in tc.name.lower() or q in tc.module.lower()
        ]
        self.table.setRowCount(0)
        for tc in self._filtered_cases:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setRowHeight(r, 36)
            self.table.setItem(r, 0, QTableWidgetItem(str(tc.id)))
            self.table.setItem(r, 1, QTableWidgetItem(tc.name))
            self.table.setItem(r, 2, QTableWidgetItem(tc.module))
            self.table.setCellWidget(r, 3, make_status_pill(f"v{tc.version}"))
            rec = self.rec_svc.get_active(tc.id)
            rec_txt = "None" if rec is None else (f"v{rec.version} (update)" if rec.needs_update else f"v{rec.version}")
            self.table.setCellWidget(r, 4, make_status_pill(rec_txt))

    def _selected_case(self):
        row = self.table.currentRow()
        if 0 <= row < len(self._filtered_cases):
            return self._filtered_cases[row]
        return None

    def _on_select(self, row: int, *_: int) -> None:
        if 0 <= row < len(self._filtered_cases):
            tc = self._filtered_cases[row]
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
        tc = self._selected_case()
        if tc is None:
            return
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
        tc = self._selected_case()
        if tc is not None:
            self.svc.duplicate(tc.id)
            self.refresh()

    def _delete(self) -> None:
        tc = self._selected_case()
        if tc is not None:
            self.svc.delete(tc.id)
            self.refresh()

    def _load_in_runner(self) -> None:
        tc = self._selected_case()
        if tc is not None and self.on_load_in_runner:
            self.on_load_in_runner(tc.id, tc.url, tc.instruction, tc.expected_results)

    def _view_steps(self) -> None:
        tc = self._selected_case()
        if tc is None:
            return
        rec = self.rec_svc.get_active(tc.id)
        if rec is None:
            QMessageBox.information(self, "No Recording", "This test case has no active recording yet.")
            return
        ViewStepsDialog(rec, self.rec_svc, self).exec()
        self.refresh()

    def _delete_recording(self) -> None:
        tc = self._selected_case()
        if tc is None:
            return
        rec = self.rec_svc.get_active(tc.id)
        if rec and rec.id is not None:
            self.rec_svc.delete(rec.id)
            self.refresh()

    def _activate_version(self) -> None:
        tc = self._selected_case()
        if tc is None:
            return
        versions = self.rec_svc.list(tc.id)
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
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        root.addLayout(
            make_page_header(
                "Test Suite Management",
                "Group test cases into suites and configure batch execution",
                "test_suites",
            )
        )

        cols = QHBoxLayout()
        cols.setSpacing(12)
        left_card, left_lay = make_card("Saved Suites", icon_name="test_suites")
        self.suite_list = QListWidget()
        left_lay.addWidget(self.suite_list)
        ref_btn = QPushButton(" Refresh Suites")
        ref_btn.setObjectName("OutlinePurpleButton")
        ref_btn.setIcon(svg_icon("refresh", "#ddd6fe", 14))
        ref_btn.clicked.connect(self.refresh)
        left_lay.addWidget(ref_btn)

        # ---- Run options (suites can now be executed from the UI)
        cfg_lbl = QLabel("Run Configuration")
        cfg_lbl.setObjectName("CardTitle")
        left_lay.addWidget(cfg_lbl)
        self.run_cred_combo = QComboBox()
        self.run_ds_combo = QComboBox()
        self.run_hosts = QLineEdit()
        self.run_hosts.setPlaceholderText("Extra allowed hosts, comma separated (e.g. qa.mycompany.com)")
        self.run_url = QLineEdit()
        self.run_url.setPlaceholderText("Default URL for cases that have none")
        self.run_headless = QCheckBox("Headless")
        left_lay.addWidget(QLabel("Credential (keyring):"))
        left_lay.addWidget(make_icon_input(self.run_cred_combo, "key"))
        left_lay.addWidget(QLabel("Dataset (run each case once per row):"))
        left_lay.addWidget(make_icon_input(self.run_ds_combo, "test_data"))
        left_lay.addWidget(make_icon_input(self.run_url, "globe"))
        left_lay.addWidget(make_icon_input(self.run_hosts, "safety"))
        left_lay.addWidget(self.run_headless)
        run_row = QHBoxLayout()
        self.run_mode_combo = QComboBox()
        self.run_mode_combo.addItems(["auto", "ai", "replay"])
        self.run_btn = QPushButton(" Run Suite")
        self.run_btn.setObjectName("PrimaryButton")
        self.run_btn.setIcon(svg_icon("play", "#ffffff", 14))
        self.run_btn.clicked.connect(self._run_suite)
        self.stop_btn = QPushButton(" Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setIcon(svg_icon("stop", "#fecdd3", 14))
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_suite)
        run_row.addWidget(self.run_mode_combo, stretch=1)
        run_row.addWidget(self.run_btn, stretch=2)
        run_row.addWidget(self.stop_btn, stretch=1)
        left_lay.addLayout(run_row)
        self.run_log = QTextEdit()
        self.run_log.setReadOnly(True)
        self.run_log.setMaximumHeight(110)
        self.run_log.setPlaceholderText("Suite execution logs will appear here...")
        left_lay.addWidget(self.run_log)
        cols.addWidget(left_card, stretch=1)

        right_card, right_lay = make_card("Create / Edit Test Suite", icon_name="edit")
        self.suite_name = QLineEdit()
        self.suite_name.setPlaceholderText("e.g. Smoke Suite")
        self.stop_fail_chk = QCheckBox("Stop on Failure")
        self.cases_list = QListWidget()
        self.cases_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)

        sn_lbl = QLabel("Suite Name")
        sn_lbl.setObjectName("CardLabel")
        right_lay.addWidget(sn_lbl)
        right_lay.addWidget(make_icon_input(self.suite_name, "tag"))
        right_lay.addWidget(self.stop_fail_chk)
        sc_lbl = QLabel("Select Test Cases (Ctrl+Click for multiple)")
        sc_lbl.setObjectName("CardLabel")
        right_lay.addWidget(sc_lbl)
        right_lay.addWidget(self.cases_list)

        create_btn = QPushButton(" Create Test Suite")
        create_btn.setObjectName("PrimaryButton")
        create_btn.setIcon(svg_icon("plus", "#ffffff", 15))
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
        self._pass_visible = False

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        root.addLayout(
            make_page_header(
                "Test Data & Secure Credentials",
                "Manage test datasets and encrypted credentials for your test automation",
                "test_data",
            )
        )

        cols = QHBoxLayout()
        cols.setSpacing(12)
        ds_card, ds_lay = make_card("Datasets (CSV / Excel / JSON)", icon_name="test_data")
        self.ds_search = QLineEdit()
        self.ds_search.setPlaceholderText("Search datasets...")
        self.ds_search.textChanged.connect(self._filter_datasets)
        ds_lay.addWidget(make_icon_input(self.ds_search, "search"))

        self.ds_list = QListWidget()
        ds_lay.addWidget(self.ds_list, stretch=1)
        imp_btn = QPushButton(" Import Dataset File...")
        imp_btn.setObjectName("OutlinePurpleButton")
        imp_btn.setIcon(svg_icon("upload", "#ddd6fe", 15))
        imp_btn.clicked.connect(self._import_dataset)
        ds_lay.addWidget(imp_btn)
        cols.addWidget(ds_card, stretch=1)

        cred_card, cred_lay = make_card("Secure Credentials (OS Keyring)", icon_name="key")
        self.cred_list = QListWidget()
        self.cred_list.setMaximumHeight(150)
        cred_lay.addWidget(self.cred_list)

        self.alias_in = QLineEdit()
        self.alias_in.setPlaceholderText("e.g., HMS, QA")
        self.user_in = QLineEdit()
        self.user_in.setPlaceholderText("Enter username")
        self.pass_in = QLineEdit()
        self.pass_in.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_in.setPlaceholderText("Enter password (stored in Windows Credential Manager)")

        self._eye_btn = QPushButton()
        self._eye_btn.setObjectName("IconButton")
        self._eye_btn.setIcon(svg_icon("eye", "#94a3b8", 16))
        self._eye_btn.clicked.connect(self._toggle_password_visibility)

        for lbl, w in [
            ("Alias (e.g., HMS, QA) *", make_icon_input(self.alias_in, "tag")),
            ("Username *", make_icon_input(self.user_in, "user")),
            ("Password *", make_icon_input(self.pass_in, "lock", trailing_widget=self._eye_btn)),
        ]:
            fl = QLabel(lbl)
            fl.setObjectName("CardLabel")
            cred_lay.addWidget(fl)
            cred_lay.addWidget(w)

        note_box = QFrame()
        note_box.setObjectName("SubCard")
        nb_lay = QHBoxLayout(note_box)
        nb_lay.setContentsMargins(10, 8, 10, 8)
        nb_ic = QLabel()
        nb_ic.setPixmap(svg_pixmap("safety", "#94a3b8", 16))
        nb_txt = QLabel(
            "Credentials are securely stored in the Windows Credential Manager (OS Keyring) "
            "and are not saved in the application."
        )
        nb_txt.setObjectName("MutedText")
        nb_txt.setWordWrap(True)
        nb_lay.addWidget(nb_ic)
        nb_lay.addWidget(nb_txt, stretch=1)
        cred_lay.addWidget(note_box)

        save_cred_btn = QPushButton(" Save Credential")
        save_cred_btn.setObjectName("PrimaryButton")
        save_cred_btn.setIcon(svg_icon("save", "#ffffff", 15))
        save_cred_btn.clicked.connect(self._save_cred)
        cred_lay.addWidget(save_cred_btn)
        cols.addWidget(cred_card, stretch=1)

        root.addLayout(cols, stretch=1)
        self.refresh()

    def _toggle_password_visibility(self) -> None:
        self._pass_visible = not self._pass_visible
        self.pass_in.setEchoMode(
            QLineEdit.EchoMode.Normal if self._pass_visible else QLineEdit.EchoMode.Password
        )
        self._eye_btn.setIcon(svg_icon("eye_off" if self._pass_visible else "eye", "#94a3b8", 16))

    def refresh(self) -> None:
        self._all_ds = [
            f"{ds.name} [{ds.source_type}] — {len(self.ds_svc.get_rows(ds))} rows"
            for ds in self.ds_svc.list_datasets()
        ]
        self._filter_datasets(self.ds_search.text())
        self.cred_list.clear()
        for c in self.cred_mgr.list_aliases():
            self.cred_list.addItem(f"{c.alias} (user: {c.username}, secret: ***)")

    def _filter_datasets(self, query: str) -> None:
        q = query.strip().lower()
        self.ds_list.clear()
        for item_txt in getattr(self, "_all_ds", []):
            if not q or q in item_txt.lower():
                self.ds_list.addItem(item_txt)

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
        self._records: list[tuple[Path, dict[str, Any]]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        root.addLayout(
            make_page_header(
                "Reports & Exports",
                "View execution results and export reports in multiple formats",
                "reports",
            )
        )

        # 6 KPI Summary Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._kpi_labels: dict[str, QLabel] = {}
        for key, lbl, ic, var in [
            ("total", "Total Runs", "play", "purple"),
            ("passed", "Passed", "check_circle", "green"),
            ("failed", "Failed", "x_circle", "red"),
            ("incomplete", "Incomplete", "hourglass", "amber"),
            ("blocked", "Blocked", "ban", "blue"),
            ("cancelled", "Cancelled", "calendar", "slate"),
        ]:
            c, val = make_kpi_card(lbl, "0", icon_name=ic, variant=var)
            self._kpi_labels[key] = val
            kpi_row.addWidget(c, stretch=1)
        root.addLayout(kpi_row)

        card, lay = make_card("Available Execution Reports", icon_name="file_text")
        filter_row = QHBoxLayout()
        filter_row.addStretch()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by Run ID or Objective...")
        self.search_input.setMinimumWidth(260)
        self.search_input.textChanged.connect(self._apply_filter)
        filter_row.addWidget(make_icon_input(self.search_input, "search"))
        lay.addLayout(filter_row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Run ID", "Mode", "Status", "Objective", "Healed", "Duration"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.table)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        for fmt, ic in [("HTML", "code"), ("PDF", "file_text"), ("Excel", "test_data")]:
            b = QPushButton(f" Export {fmt}")
            b.setObjectName("PrimaryButton" if fmt == "HTML" else "SecondaryButton")
            b.setIcon(svg_icon(ic, "#ffffff" if fmt == "HTML" else "#e2e8f0", 15))
            b.clicked.connect(lambda _=False, f=fmt: self._export(f))
            btn_row.addWidget(b, stretch=1)
        ref_btn = QPushButton(" Refresh")
        ref_btn.setObjectName("SecondaryButton")
        ref_btn.setIcon(svg_icon("refresh", "#e2e8f0", 15))
        ref_btn.clicked.connect(self.refresh)
        btn_row.addWidget(ref_btn, stretch=1)
        lay.addLayout(btn_row)

        root.addWidget(card, stretch=1)
        self.refresh()

    def refresh(self) -> None:
        self._records = []
        if REPORTS_DIR.exists():
            for p in sorted(REPORTS_DIR.glob("report_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    self._records.append((p, data))
                except Exception:  # noqa: BLE001
                    continue

        self._kpi_labels["total"].setText(str(len(self._records)))
        self._kpi_labels["passed"].setText(str(sum(1 for _, d in self._records if d.get("status") == "PASS")))
        self._kpi_labels["failed"].setText(
            str(sum(1 for _, d in self._records if d.get("status") in ("FAIL", "ERROR")))
        )
        self._kpi_labels["incomplete"].setText(
            str(sum(1 for _, d in self._records if d.get("status") == "INCOMPLETE"))
        )
        self._kpi_labels["blocked"].setText(str(sum(1 for _, d in self._records if d.get("status") == "BLOCKED")))
        self._kpi_labels["cancelled"].setText(
            str(sum(1 for _, d in self._records if d.get("status") == "CANCELLED"))
        )
        self._apply_filter(self.search_input.text())

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()
        self._paths = []
        self.table.setRowCount(0)
        for p, data in self._records:
            hay = f"{data.get('run_id', '')} {data.get('objective', '')}".lower()
            if q and q not in hay:
                continue
            self._paths.append(p)
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setRowHeight(r, 36)
            status_txt = str(data.get("status", ""))
            healed = data.get("healed_steps", [])
            healed_txt = "Yes" if healed else "No"
            self.table.setItem(r, 0, QTableWidgetItem(str(data.get("run_id", ""))))
            self.table.setItem(r, 1, QTableWidgetItem(str(data.get("mode", "ai"))))
            self.table.setCellWidget(r, 2, make_status_pill(status_txt))
            self.table.setItem(r, 3, QTableWidgetItem(str(data.get("objective", ""))[:80]))
            self.table.setItem(r, 4, QTableWidgetItem(healed_txt))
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
