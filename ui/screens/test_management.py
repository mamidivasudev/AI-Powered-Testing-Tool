"""Phase 4 PySide6 screens: Test Cases, Test Suites, Test Data & Credentials, and Reports."""

from __future__ import annotations

from datetime import datetime
import json
import threading
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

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
from core.models import (
    AssertionOutcome,
    AssertionSpec,
    AssertionType,
    ExecutionReport,
    ExecutionStatus,
    ExecutionStepRecord,
    RecordedLocator,
    RecordedStep,
    Recording,
)
from core.observation.element_picker import ElementPicker
from core.recording.exporters import export_playwright_python, export_recording_json
from database.repositories.db import DatabaseManager
from reporting.exporters.exporter import ReportExporter
from services.components.service import ComponentService
from services.datasets.service import DatasetService
from services.recordings.service import RecordingService
from services.test_cases.keyword_parser import (
    import_test_cases_from_file,
    parse_bdd_text,
    parse_keyword_script,
)
from services.test_cases.service import TestCaseService
from services.projects.store import EnvironmentProfile, ProjectStore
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


_STEP_ACTIONS = [
    ("OPEN_URL (navigate)", "navigate"),
    ("CLICK (click)", "click"),
    ("DOUBLE_CLICK (double_click)", "double_click"),
    ("RIGHT_CLICK (right_click)", "right_click"),
    ("FILL (fill)", "fill"),
    ("CLEAR (clear_input)", "clear_input"),
    ("SELECT_OPTION (select_option)", "select_option"),
    ("CHECK (check)", "check"),
    ("UNCHECK (uncheck)", "uncheck"),
    ("PRESS_KEY (press_key)", "press_key"),
    ("HOVER (hover)", "hover"),
    ("SCROLL (scroll)", "scroll"),
    ("WAIT_FOR_ELEMENT (wait_for_element)", "wait_for_element"),
    ("WAIT_FOR_TEXT (wait_for_text)", "wait_for_text"),
    ("WAIT_FOR_URL (wait_for_url)", "wait_for_url"),
    ("SWITCH_TAB (switch_tab)", "switch_tab"),
    ("SWITCH_FRAME (switch_frame)", "switch_frame"),
    ("TAKE_SCREENSHOT (take_screenshot)", "take_screenshot"),
    ("EXTRACT_VALUE (extract_value)", "extract_value"),
    ("SET_VARIABLE (set_variable)", "set_variable"),
]


class StepEditDialog(QDialog):
    """Add or edit a No-Code RecordedStep with optional Visual Element Inspector."""

    def __init__(
        self,
        base_url: str = "",
        step: RecordedStep | None = None,
        index: int = 1,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.base_url = base_url
        self._step = step
        self._index = index
        self._picked_fp: dict[str, Any] = dict(step.element_fingerprint) if step else {}
        self._picked_locs: list[RecordedLocator] = list(step.locators) if step else []
        self.setWindowTitle("Edit Step" if step else "Add No-Code Step")
        self.setMinimumWidth(500)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.action_combo = QComboBox()
        for label, act in _STEP_ACTIONS:
            self.action_combo.addItem(label, act)
        if step:
            idx = self.action_combo.findData(step.action)
            if idx >= 0:
                self.action_combo.setCurrentIndex(idx)

        loc_row = QHBoxLayout()
        self.locator_in = QLineEdit(step.locators[0].value if (step and step.locators) else "")
        self.locator_in.setPlaceholderText("CSS, role=, [data-testid=...], or click Pick Element")
        pick_btn = QPushButton("Pick Element")
        pick_btn.setObjectName("OutlinePurpleButton")
        pick_btn.clicked.connect(self._pick_element)
        loc_row.addWidget(self.locator_in, stretch=1)
        loc_row.addWidget(pick_btn)

        self.value_in = QLineEdit(step.value if step else "")
        self.value_in.setPlaceholderText("Input value, URL, {{PLACEHOLDER}}, or key")
        self.var_in = QLineEdit(step.variable_name if step else "")
        self.var_in.setPlaceholderText("Optional variable name (for extract_value / set_variable)")
        self.wait_combo = QComboBox()
        self.wait_combo.addItems(["load", "none", "network_idle", "url_change", "text"])
        if step:
            self.wait_combo.setCurrentText(step.wait_after)
        self.comment_in = QLineEdit(step.comment if step else "")
        self.comment_in.setPlaceholderText("Optional step note / comment")
        self.enabled_chk = QCheckBox("Enabled")
        self.enabled_chk.setChecked(step.enabled if step else True)
        self.cleanup_chk = QCheckBox("Cleanup Step (runs in teardown)")
        self.cleanup_chk.setChecked(step.is_cleanup if step else False)

        form.addRow("Action Keyword", self.action_combo)
        form.addRow("Target Locator", loc_row)
        form.addRow("Value / URL / Key", self.value_in)
        form.addRow("Variable Name", self.var_in)
        form.addRow("Wait After", self.wait_combo)
        form.addRow("Comment", self.comment_in)
        form.addRow("", self.enabled_chk)
        form.addRow("", self.cleanup_chk)
        lay.addLayout(form)

        row = QHBoxLayout()
        ok_b = QPushButton("Save Step")
        ok_b.setObjectName("PrimaryButton")
        ok_b.clicked.connect(self.accept)
        cancel_b = QPushButton("Cancel")
        cancel_b.setObjectName("SecondaryButton")
        cancel_b.clicked.connect(self.reject)
        row.addStretch()
        row.addWidget(cancel_b)
        row.addWidget(ok_b)
        lay.addLayout(row)

    def _pick_element(self) -> None:
        url = self.base_url.strip()
        if not url:
            url, ok = QInputDialog.getText(self, "Target URL", "Enter URL to open in Element Picker:")
            if not ok or not url.strip():
                return
            url = url.strip()
        try:
            picked = ElementPicker(AppSettings()).pick(url)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Element Picker", str(exc))
            return
        if picked and picked.locators:
            self._picked_locs = picked.locators
            self._picked_fp = picked.fingerprint
            self.locator_in.setText(picked.locators[0].value)

    def to_step(self) -> RecordedStep:
        loc_txt = self.locator_in.text().strip()
        locs = list(self._picked_locs)
        if loc_txt and (not locs or locs[0].value != loc_txt):
            locs = [RecordedLocator(strategy="css", value=loc_txt)] + [l for l in locs if l.value != loc_txt]
        elif not loc_txt:
            locs = []
        return RecordedStep(
            step_id=self._step.step_id if self._step else uuid4().hex[:8],
            index=self._index,
            action=self.action_combo.currentData(),
            locators=locs,
            value=self.value_in.text(),
            element_fingerprint=self._picked_fp,
            wait_after=self.wait_combo.currentText(),  # type: ignore[arg-type]
            enabled=self.enabled_chk.isChecked(),
            comment=self.comment_in.text().strip(),
            is_cleanup=self.cleanup_chk.isChecked(),
            variable_name=self.var_in.text().strip(),
            source=self._step.source if self._step else "builder",
        )


class ViewStepsDialog(QDialog):
    """View, edit/reorder/delete steps & assertions, and export a Recording as Playwright .py or JSON."""

    def __init__(self, rec: Recording, rec_svc: RecordingService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rec = rec.model_copy(deep=True)
        self.rec_svc = rec_svc
        self.setWindowTitle(f"Recording v{rec.version} Step & Assertion Builder ({rec.source})")
        self.resize(900, 560)

        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()

        # Tab 1: Steps (No-Code Builder)
        steps_tab = QWidget()
        s_lay = QVBoxLayout(steps_tab)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["#", "Enabled", "Action", "Target Label", "Value (Placeholders)", "Wait"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        s_lay.addWidget(self.table)

        step_btns1 = QHBoxLayout()
        for label, cb in [
            ("Add Step", self._add_step),
            ("Insert Step", self._insert_step),
            ("Edit Step", self._edit_step),
            ("Duplicate", self._dup_step),
            ("Toggle Enable", self._toggle_step),
        ]:
            b = QPushButton(label)
            b.setObjectName("OutlinePurpleButton" if label == "Add Step" else "SecondaryButton")
            b.clicked.connect(cb)
            step_btns1.addWidget(b)
        s_lay.addLayout(step_btns1)

        step_btns = QHBoxLayout()
        for label, cb in [
            ("Move Up", self._move_up),
            ("Move Down", self._move_down),
            ("Edit Value", self._edit_value),
            ("Delete Step", self._delete_step),
            ("Insert Component", self._insert_component),
            ("Save as Component", self._save_as_component),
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
            self.table.setItem(r, 1, QTableWidgetItem("Yes" if s.enabled else "No"))
            self.table.setItem(r, 2, QTableWidgetItem(s.action))
            self.table.setItem(r, 3, QTableWidgetItem(str(target)))
            self.table.setItem(r, 4, QTableWidgetItem(s.value))
            self.table.setItem(r, 5, QTableWidgetItem(s.wait_after))

    def _add_step(self) -> None:
        dlg = StepEditDialog(base_url=self.rec.base_url, index=len(self.rec.steps) + 1, parent=self)
        if dlg.exec():
            self.rec.steps.append(dlg.to_step())
            self._populate()
            self._populate_assertions()

    def _insert_step(self) -> None:
        r = self.table.currentRow()
        pos = r if 0 <= r < len(self.rec.steps) else len(self.rec.steps)
        dlg = StepEditDialog(base_url=self.rec.base_url, index=pos + 1, parent=self)
        if dlg.exec():
            self.rec.steps.insert(pos, dlg.to_step())
            self._populate()
            self._populate_assertions()

    def _edit_step(self) -> None:
        r = self.table.currentRow()
        if not (0 <= r < len(self.rec.steps)):
            return
        dlg = StepEditDialog(base_url=self.rec.base_url, step=self.rec.steps[r], index=r + 1, parent=self)
        if dlg.exec():
            self.rec.steps[r] = dlg.to_step()
            self._populate()
            self._populate_assertions()

    def _dup_step(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rec.steps):
            cp = self.rec.steps[r].model_copy(deep=True)
            cp.step_id = uuid4().hex[:8]
            self.rec.steps.insert(r + 1, cp)
            self._populate()
            self._populate_assertions()

    def _toggle_step(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rec.steps):
            self.rec.steps[r].enabled = not self.rec.steps[r].enabled
            self._populate()

    def _insert_component(self) -> None:
        svc = ComponentService(self.rec_svc.db)
        comps = svc.list_components()
        if not comps:
            QMessageBox.information(self, "No Components", "Save steps as a reusable component first.")
            return
        names = [f"{c.name} (v{c.version})" for c in comps]
        choice, ok = QInputDialog.getItem(self, "Insert Reusable Component", "Component:", names, 0, False)
        if not ok or not choice:
            return
        comp = comps[names.index(choice)]
        c_steps, c_asserts = svc.instantiate(comp)
        self.rec.steps.extend(c_steps)
        self.rec.assertions.extend(c_asserts)
        self._populate()
        self._populate_assertions()

    def _save_as_component(self) -> None:
        if not self.rec.steps:
            QMessageBox.warning(self, "Empty", "No steps to save as a component.")
            return
        name, ok = QInputDialog.getText(self, "Save Reusable Component", "Component Name (e.g. Login):")
        if not ok or not name.strip():
            return
        ComponentService(self.rec_svc.db).save_component(name.strip(), self.rec.steps, self.rec.assertions)
        QMessageBox.information(self, "Saved", f"Saved reusable component '{name.strip()}'.")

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


class ManualTestExecutionDialog(QDialog):
    """Manual QA step-by-step execution workspace generating a standard ExecutionReport."""

    def __init__(
        self,
        test_case,
        db: DatabaseManager,
        recording: Recording | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tc = test_case
        self.db = db
        self.rec = recording
        self.setWindowTitle(f"Manual Test Execution — {test_case.name}")
        self.resize(920, 540)
        self._started_at = datetime.now().isoformat(timespec="seconds")
        self._attachments: list[str] = []

        lay = QVBoxLayout(self)
        hdr = QLabel(f"<b>Test Case #{test_case.id}:</b> {test_case.name} &nbsp;|&nbsp; <b>URL:</b> {test_case.url or '(none)'}")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["#", "Action / Step", "Test Data", "Expected Result", "Actual Result", "Status"]
        )
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table)

        rows_data: list[tuple[str, str, str]] = []
        if recording and recording.steps:
            for s in recording.steps:
                if not s.enabled:
                    continue
                target = s.locators[0].value if s.locators else ""
                rows_data.append((f"{s.action} {target}".strip(), s.value, s.comment or ""))
        else:
            for line in (test_case.instruction or "").splitlines():
                if line.strip():
                    rows_data.append((line.strip(), "", ""))
        if not rows_data:
            rows_data.append((test_case.instruction or "Execute test case", "", test_case.expected_results))

        for idx, (act, data_txt, exp_txt) in enumerate(rows_data, start=1):
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setRowHeight(r, 38)
            self.table.setItem(r, 0, QTableWidgetItem(str(idx)))
            self.table.setItem(r, 1, QTableWidgetItem(act))
            self.table.setItem(r, 2, QTableWidgetItem(data_txt))
            self.table.setItem(r, 3, QTableWidgetItem(exp_txt or test_case.expected_results))
            self.table.setItem(r, 4, QTableWidgetItem(""))
            st_combo = QComboBox()
            st_combo.addItems(["PASS", "FAIL", "BLOCKED", "NOT RUN"])
            self.table.setCellWidget(r, 5, st_combo)

        btn_row = QHBoxLayout()
        attach_btn = QPushButton("Attach Screenshot...")
        attach_btn.setObjectName("SecondaryButton")
        attach_btn.clicked.connect(self._attach_screenshot)
        save_btn = QPushButton("Complete & Save Report")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._complete_run)
        btn_row.addWidget(attach_btn)
        btn_row.addStretch()
        btn_row.addWidget(save_btn)
        lay.addLayout(btn_row)

    def _attach_screenshot(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "Attach Screenshot", "", "Images (*.png *.jpg *.jpeg)")
        if path_str:
            self._attachments.append(path_str)
            QMessageBox.information(self, "Attached", f"Attached screenshot: {Path(path_str).name}")

    def _complete_run(self) -> None:
        steps: list[ExecutionStepRecord] = []
        outcomes: list[AssertionOutcome] = []
        statuses: list[str] = []
        for r in range(self.table.rowCount()):
            act = self.table.item(r, 1).text()
            actual = self.table.item(r, 4).text().strip()
            exp = self.table.item(r, 3).text().strip()
            st = self.table.cellWidget(r, 5).currentText()  # type: ignore[union-attr]
            statuses.append(st)
            steps.append(
                ExecutionStepRecord(
                    step_number=r + 1,
                    phase="MANUAL",
                    tool_name="manual_step",
                    result_summary=f"{act} -> {actual or st}",
                    status="OK" if st == "PASS" else st,
                    source="manual",
                    url=self.tc.url,
                )
            )
            if exp:
                outcomes.append(
                    AssertionOutcome(
                        assertion_id=f"M{r + 1}",
                        passed=(st == "PASS"),
                        expected_value=exp,
                        actual_value=actual or st,
                        evidence=f"Manual tester marked step {r + 1} as {st}",
                    )
                )

        if "FAIL" in statuses:
            overall = ExecutionStatus.FAIL
        elif "BLOCKED" in statuses:
            overall = ExecutionStatus.BLOCKED
        elif all(s == "PASS" for s in statuses) and statuses:
            overall = ExecutionStatus.PASS
        else:
            overall = ExecutionStatus.INCOMPLETE

        run_id = uuid4().hex[:12]
        rep = ExecutionReport(
            run_id=run_id,
            objective=self.tc.instruction,
            url=self.tc.url,
            status=overall,
            mode="manual",
            started_at=self._started_at,
            ended_at=datetime.now().isoformat(timespec="seconds"),
            total_actions=len(steps),
            steps=steps,
            assertions=outcomes,
            screenshots=list(self._attachments),
            summary=f"Manual execution finished with status {overall.value}",
        )
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        (REPORTS_DIR / f"report_{run_id}.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
        self.db.save_execution_report(rep, project_name=self.tc.project_name, test_case_id=self.tc.id)
        QMessageBox.information(self, "Manual Run Saved", f"Report {run_id} saved ({overall.value}).")
        self.accept()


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

        ai_gen_btn = QPushButton(" AI Generate")
        ai_gen_btn.setObjectName("OutlinePurpleButton")
        ai_gen_btn.clicked.connect(self._ai_generate_cases)

        rtm_btn = QPushButton(" Requirements & RTM")
        rtm_btn.setObjectName("OutlinePurpleButton")
        rtm_btn.clicked.connect(self._open_rtm)
        root.addLayout(
            make_page_header(
                "Test Case Management",
                "Create, edit, organize and manage automated test cases",
                "test_cases",
                right_widgets=[ai_gen_btn, rtm_btn],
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
            ("Step Builder", "list", self._open_step_builder),
            ("Run Manually", "play", self._run_manually),
            ("Import", "upload", self._import_cases_or_keywords),
            ("Delete Rec", "trash", self._delete_recording),
            ("Activate Ver", "check_circle", self._activate_version),
        ]:
            b = QPushButton(f" {lbl}")
            b.setObjectName("OutlinePurpleButton")
            b.setIcon(svg_icon(ic, "#ddd6fe", 14))
            b.clicked.connect(cb)
            rec_row.addWidget(b)
        left_lay.addLayout(rec_row)
        cols.addWidget(left_card, stretch=1)

        right_card, right_lay = make_card("Create / Edit Test Case", icon_name="edit")
        editor_tabs = QTabWidget()

        # Tab 1: Overview
        ov_tab = QWidget()
        ov_lay = QVBoxLayout(ov_tab)
        self.name_in = QLineEdit()
        self.name_in.setPlaceholderText("Enter test case name...")
        self.module_in = QLineEdit("General")
        self.submodule_in = QLineEdit()
        self.submodule_in.setPlaceholderText("Optional submodule")
        self.url_in = QLineEdit()
        self.url_in.setPlaceholderText("https://app.example.com/path")
        self.priority_in = QComboBox()
        self.priority_in.addItems(["High", "Medium", "Low"])
        self.expected_in = QLineEdit()
        self.expected_in.setPlaceholderText("Expected text or assertion | separated")
        for lbl, w in [
            ("Name", make_icon_input(self.name_in, "tag")),
            ("Module", make_icon_input(self.module_in, "projects")),
            ("Submodule", make_icon_input(self.submodule_in, "projects")),
            ("Target URL", make_icon_input(self.url_in, "globe")),
            ("Priority", make_icon_input(self.priority_in, "alert_circle")),
            ("Expected Result(s) (| separated)", make_icon_input(self.expected_in, "check_circle")),
        ]:
            fl = QLabel(lbl)
            fl.setObjectName("CardLabel")
            ov_lay.addWidget(fl)
            ov_lay.addWidget(w)
        ov_lay.addStretch()
        editor_tabs.addTab(ov_tab, "Overview")

        # Tab 2: Pre/Post & Instruction
        inst_tab = QWidget()
        it_lay = QVBoxLayout(inst_tab)
        self.pre_in = QLineEdit()
        self.pre_in.setPlaceholderText("Preconditions (e.g. User account exists)")
        self.post_in = QLineEdit()
        self.post_in.setPlaceholderText("Postconditions (e.g. Session cleaned up)")
        self.inst_in = QTextEdit()
        self.inst_in.setPlaceholderText("Describe the test steps in natural language or Given/When/Then...")
        for lbl, w in [
            ("Preconditions", self.pre_in),
            ("Postconditions", self.post_in),
            ("Natural Language Instruction", self.inst_in),
        ]:
            fl = QLabel(lbl)
            fl.setObjectName("CardLabel")
            it_lay.addWidget(fl)
            it_lay.addWidget(w)
        editor_tabs.addTab(inst_tab, "Steps & Preconditions")

        # Tab 3: Lifecycle & Mode
        lc_tab = QWidget()
        lc_lay = QFormLayout(lc_tab)
        self.test_type_in = QComboBox()
        self.test_type_in.addItems(["Functional", "Regression", "Smoke", "Negative", "E2E"])
        self.exec_mode_in = QComboBox()
        self.exec_mode_in.addItems(["auto", "ai", "replay", "manual"])
        self.lifecycle_in = QComboBox()
        self.lifecycle_in.addItems(["Draft", "Ready for Review", "Approved", "Active", "Deprecated", "Archived"])
        self.tester_in = QLineEdit()
        self.reviewer_in = QLineEdit()
        self.tags_in = QLineEdit()
        lc_lay.addRow("Test Type", self.test_type_in)
        lc_lay.addRow("Execution Mode", self.exec_mode_in)
        lc_lay.addRow("Lifecycle Status", self.lifecycle_in)
        lc_lay.addRow("Assigned Tester", self.tester_in)
        lc_lay.addRow("Reviewed By", self.reviewer_in)
        lc_lay.addRow("Tags", self.tags_in)
        editor_tabs.addTab(lc_tab, "Lifecycle & Mode")

        right_lay.addWidget(editor_tabs, stretch=1)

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

    def _open_rtm(self) -> None:
        from ui.screens.quality import RequirementsRTMDialog

        RequirementsRTMDialog(self.svc.db, self).exec()

    def _ai_generate_cases(self) -> None:
        title, ok = QInputDialog.getText(self, "AI Test Case Generator", "Feature / Requirement Title:")
        if not ok or not title.strip():
            return
        from ai.generation.test_generator import AITestCaseGenerator
        from ai.provider import OllamaAIProvider

        gen = AITestCaseGenerator(OllamaAIProvider())
        cases = gen.generate_from_requirement(title=title.strip(), url=self.url_in.text().strip())
        for c in cases:
            self.svc.create(
                name=c.name,
                instruction=c.instruction,
                expected_results=c.expected_results,
                url=self.url_in.text().strip(),
                priority=c.priority,
                test_type=c.test_type,
                lifecycle_status="Draft",
            )
        self.refresh()
        QMessageBox.information(self, "Generated", f"Created {len(cases)} Draft test cases for review.")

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
            self.submodule_in.setText(getattr(tc, "submodule", ""))
            self.url_in.setText(tc.url)
            self.priority_in.setCurrentText(tc.priority)
            self.expected_in.setText(tc.expected_results)
            self.pre_in.setText(getattr(tc, "preconditions", ""))
            self.post_in.setText(getattr(tc, "postconditions", ""))
            self.inst_in.setPlainText(tc.instruction)
            self.test_type_in.setCurrentText(getattr(tc, "test_type", "Functional"))
            self.exec_mode_in.setCurrentText(getattr(tc, "execution_mode", "auto"))
            self.lifecycle_in.setCurrentText(getattr(tc, "lifecycle_status", "Draft"))
            self.tester_in.setText(getattr(tc, "assigned_tester", ""))
            self.reviewer_in.setText(getattr(tc, "reviewed_by", ""))
            self.tags_in.setText(getattr(tc, "tags", ""))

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
            tags=self.tags_in.text(),
            submodule=self.submodule_in.text(),
            test_type=self.test_type_in.currentText(),
            preconditions=self.pre_in.text(),
            postconditions=self.post_in.text(),
            execution_mode=self.exec_mode_in.currentText(),
            lifecycle_status=self.lifecycle_in.currentText(),
            assigned_tester=self.tester_in.text(),
            reviewed_by=self.reviewer_in.text(),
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
            tags=self.tags_in.text(),
            submodule=self.submodule_in.text(),
            test_type=self.test_type_in.currentText(),
            preconditions=self.pre_in.text(),
            postconditions=self.post_in.text(),
            execution_mode=self.exec_mode_in.currentText(),
            lifecycle_status=self.lifecycle_in.currentText(),
            assigned_tester=self.tester_in.text(),
            reviewed_by=self.reviewer_in.text(),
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
        self._open_step_builder()

    def _open_step_builder(self) -> None:
        tc = self._selected_case()
        if tc is None:
            QMessageBox.information(self, "Select Test Case", "Select a test case first.")
            return
        rec = self.rec_svc.get_active(tc.id)
        if rec is None:
            rec = self.rec_svc.save(
                tc.id,
                Recording(base_url=tc.url, source="builder", steps=[], assertions=[]),
                make_active=True,
            )
        ViewStepsDialog(rec, self.rec_svc, self).exec()
        self.refresh()

    def _run_manually(self) -> None:
        tc = self._selected_case()
        if tc is None:
            QMessageBox.information(self, "Select Test Case", "Select a test case first.")
            return
        rec = self.rec_svc.get_active(tc.id)
        ManualTestExecutionDialog(tc, self.svc.db, recording=rec, parent=self).exec()

    def _import_cases_or_keywords(self) -> None:
        choice, ok = QInputDialog.getItem(
            self,
            "Import Test Case",
            "Source:",
            ["Keyword Script (OPEN_URL | ...)", "BDD (Given / When / Then)", "CSV / Excel / JSON File"],
            0,
            False,
        )
        if not ok:
            return
        if choice.startswith("Keyword"):
            txt, ok2 = QInputDialog.getMultiLineText(
                self,
                "Keyword Script",
                "Enter lines (e.g. OPEN_URL | http://... \\n FILL | #user | demo \\n CLICK | button[type=submit] \\n ASSERT | Welcome):",
            )
            if not ok2 or not txt.strip():
                return
            try:
                rec, exp_list = parse_keyword_script(txt, base_url=self.url_in.text().strip())
            except ValueError as exc:
                QMessageBox.warning(self, "Parse Error", str(exc))
                return
            tc = self.svc.create(
                name=self.name_in.text().strip() or "Keyword Test Case",
                instruction=txt.strip(),
                expected_results=" | ".join(exp_list),
                url=rec.base_url,
                automation_status="Automated",
            )
            self.rec_svc.save(tc.id, rec, make_active=True)
            self.refresh()
        elif choice.startswith("BDD"):
            txt, ok2 = QInputDialog.getMultiLineText(
                self,
                "BDD Given / When / Then",
                "Enter Given/When/Then scenario:",
            )
            if not ok2 or not txt.strip():
                return
            inst, exp = parse_bdd_text(txt)
            self.inst_in.setPlainText(inst)
            self.expected_in.setText(exp)
        else:
            path_str, _ = QFileDialog.getOpenFileName(self, "Import Test Cases", "", "Files (*.csv *.xlsx *.json)")
            if not path_str:
                return
            rows = import_test_cases_from_file(Path(path_str))
            for r in rows:
                name = str(r.get("name") or r.get("Name") or "Imported Case")
                inst = str(r.get("instruction") or r.get("Instruction") or name)
                exp = str(r.get("expected_results") or r.get("Expected") or "")
                url = str(r.get("url") or r.get("URL") or "")
                self.svc.create(name=name, instruction=inst, expected_results=exp, url=url)
            self.refresh()
            QMessageBox.information(self, "Imported", f"Imported {len(rows)} test case(s).")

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
        project_store: ProjectStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings or AppSettings()
        self.on_run_finished = on_run_finished
        self.project_store = project_store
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
        suite_act_row = QHBoxLayout()
        ref_btn = QPushButton(" Refresh")
        ref_btn.setObjectName("OutlinePurpleButton")
        ref_btn.setIcon(svg_icon("refresh", "#ddd6fe", 14))
        ref_btn.clicked.connect(self.refresh)
        dup_suite_btn = QPushButton(" Duplicate")
        dup_suite_btn.setObjectName("SecondaryButton")
        dup_suite_btn.clicked.connect(self._duplicate_suite)
        del_suite_btn = QPushButton(" Delete")
        del_suite_btn.setObjectName("DangerButton")
        del_suite_btn.clicked.connect(self._delete_suite)
        suite_act_row.addWidget(ref_btn)
        suite_act_row.addWidget(dup_suite_btn)
        suite_act_row.addWidget(del_suite_btn)
        left_lay.addLayout(suite_act_row)

        # ---- Run options (suites can now be executed from the UI)
        cfg_lbl = QLabel("Run Configuration")
        cfg_lbl.setObjectName("CardTitle")
        left_lay.addWidget(cfg_lbl)
        self.run_env_combo = QComboBox()
        self.run_env_combo.setToolTip(
            "Applies the environment's allowed hosts, read-only / destructive / approval rules to the whole suite"
        )
        self.run_cred_combo = QComboBox()
        self.run_ds_combo = QComboBox()
        self.run_hosts = QLineEdit()
        self.run_hosts.setPlaceholderText("Extra allowed hosts, comma separated (e.g. qa.mycompany.com)")
        self.run_url = QLineEdit()
        self.run_url.setPlaceholderText("Default URL for cases that have none")
        self.run_headless = QCheckBox("Headless")
        left_lay.addWidget(QLabel("Environment (safety rules):"))
        left_lay.addWidget(make_icon_input(self.run_env_combo, "globe"))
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
        self.run_btn.clicked.connect(lambda: self._run_suite(failed_only=False))
        self.rerun_failed_btn = QPushButton(" Run Failed")
        self.rerun_failed_btn.setObjectName("OutlinePurpleButton")
        self.rerun_failed_btn.clicked.connect(lambda: self._run_suite(failed_only=True))
        self.stop_btn = QPushButton(" Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setIcon(svg_icon("stop", "#fecdd3", 14))
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_suite)
        run_row.addWidget(self.run_mode_combo, stretch=1)
        run_row.addWidget(self.run_btn, stretch=2)
        run_row.addWidget(self.rerun_failed_btn, stretch=1)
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
        self.suite_type_combo = QComboBox()
        self.suite_type_combo.addItems(["Regression", "Smoke", "Sanity", "Functional", "E2E", "Custom"])
        self.stop_fail_chk = QCheckBox("Stop on Failure")
        self.parallel_chk = QCheckBox("Controlled Parallel Execution")
        self.cases_list = QListWidget()
        self.cases_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)

        sn_lbl = QLabel("Suite Name")
        sn_lbl.setObjectName("CardLabel")
        right_lay.addWidget(sn_lbl)
        right_lay.addWidget(make_icon_input(self.suite_name, "tag"))
        st_lbl = QLabel("Suite Type")
        st_lbl.setObjectName("CardLabel")
        right_lay.addWidget(st_lbl)
        right_lay.addWidget(self.suite_type_combo)
        opts_r = QHBoxLayout()
        opts_r.addWidget(self.stop_fail_chk)
        opts_r.addWidget(self.parallel_chk)
        right_lay.addLayout(opts_r)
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

    def _open_rtm(self) -> None:
        from ui.screens.quality import RequirementsRTMDialog

        RequirementsRTMDialog(self.svc.db, self).exec()

    def _ai_generate_cases(self) -> None:
        title, ok = QInputDialog.getText(self, "AI Test Case Generator", "Feature / Requirement Title:")
        if not ok or not title.strip():
            return
        from ai.generation.test_generator import AITestCaseGenerator
        from ai.provider import OllamaAIProvider

        gen = AITestCaseGenerator(OllamaAIProvider())
        cases = gen.generate_from_requirement(title=title.strip(), url=self.url_in.text().strip())
        for c in cases:
            self.svc.create(
                name=c.name,
                instruction=c.instruction,
                expected_results=c.expected_results,
                url=self.url_in.text().strip(),
                priority=c.priority,
                test_type=c.test_type,
                lifecycle_status="Draft",
            )
        self.refresh()
        QMessageBox.information(self, "Generated", f"Created {len(cases)} Draft test cases for review.")

    def refresh(self) -> None:
        self.suite_list.clear()
        self._suite_ids = []
        for s in self.suite_svc.list_suites():
            cases = self.suite_svc.get_suite_cases(s.id)
            self._suite_ids.append(s.id)
            self.suite_list.addItem(f"{s.name} ({len(cases)} cases, stop_on_failure={s.stop_on_failure})")
        prev_env = self.run_env_combo.currentText()
        self.run_env_combo.clear()
        self.run_env_combo.addItem("(none - global settings)", None)
        if self.project_store is not None:
            for proj in self.project_store.load():
                for env in proj.environments:
                    self.run_env_combo.addItem(f"{proj.name} / {env.name}", (proj.name, env.name))
        idx = self.run_env_combo.findText(prev_env) if prev_env else -1
        self.run_env_combo.setCurrentIndex(max(idx, 0))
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
    def _selected_environment(self) -> tuple[str, EnvironmentProfile] | None:
        """(project_name, environment) chosen in the run panel, or None for global settings."""
        sel = self.run_env_combo.currentData()
        if sel is None or self.project_store is None:
            return None
        proj_name, env_name = sel
        for proj in self.project_store.load():
            if proj.name == proj_name:
                for env in proj.environments:
                    if env.name == env_name:
                        return proj_name, env
        return None

    @staticmethod
    def _apply_environment(run_settings: AppSettings, env: EnvironmentProfile, extra_hosts: list[str]) -> None:
        """Scope a run's ExecutionConfig to an environment (same rules the AI Test Assistant applies)."""
        ex = run_settings.execution
        ex.allowed_hosts = list(dict.fromkeys([*env.allowed_hosts, *extra_hosts]))
        ex.allowed_asset_hosts = list(dict.fromkeys([*ex.allowed_asset_hosts, *env.allowed_asset_hosts]))
        ex.read_only = env.read_only
        ex.allow_destructive = env.allow_destructive and not env.read_only
        ex.require_approval_for_sensitive = ex.require_approval_for_sensitive or env.require_approval_for_sensitive

    def _run_suite(self, failed_only: bool = False) -> None:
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
        project_name, environment_name = "Hospital Management", "Local"
        selected = self._selected_environment()
        if selected is not None:
            project_name, env = selected
            environment_name = env.name
            self._apply_environment(run_settings, env, extra)
            default_url = default_url or env.base_url
        secrets: dict[str, str] = {}
        alias = self.run_cred_combo.currentData() or ""
        if alias:
            try:
                secrets = self.cred_mgr.get_secrets_for_alias(alias)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Credential error", str(exc))
                return
        ds = self.run_ds_combo.currentData()
        rows = self.ds_svc.get_rows(ds, enabled_only=True) if ds is not None else None

        self._stop_event.clear()
        self.run_log.clear()
        self.run_btn.setEnabled(False)
        self.rerun_failed_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        suite_mode = self.run_mode_combo.currentText()

        def worker() -> None:
            try:
                orch = AgentOrchestrator(settings=run_settings)
                reports = self.suite_svc.run_suite(
                    suite_id,
                    orch,
                    default_url=default_url,
                    project_name=project_name,
                    environment_name=environment_name,
                    secrets=secrets,
                    dataset_rows=rows,
                    stop_event=self._stop_event,
                    mode=suite_mode,  # type: ignore[arg-type]
                    failed_only=failed_only,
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

    def _duplicate_suite(self) -> None:
        row = self.suite_list.currentRow()
        if 0 <= row < len(self._suite_ids):
            self.suite_svc.duplicate_suite(self._suite_ids[row])
            self.refresh()

    def _delete_suite(self) -> None:
        row = self.suite_list.currentRow()
        if 0 <= row < len(self._suite_ids):
            if self._worker is not None and self._worker.is_alive():
                QMessageBox.information(self, "Suite running", "Stop the running suite before deleting suites.")
                return
            ans = QMessageBox.question(
                self,
                "Delete Suite?",
                f"Delete suite '{self.suite_list.item(row).text()}'? This cannot be undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            self.suite_svc.delete_suite(self._suite_ids[row])
            self.refresh()

    def cleanup(self) -> None:
        """Stop a running suite and let Chromium shut down before the window closes."""
        self._stop_event.set()
        if self._worker is not None and self._worker.is_alive():
            self._worker.join(timeout=15)

    def _stop_suite(self) -> None:
        self._stop_event.set()
        self.run_log.append("Stopping after the current case...")

    def _on_case_done(self, text: str) -> None:
        self.run_log.append(text)

    def _on_suite_finished(self, text: str) -> None:
        self.run_log.append(text)
        self.run_btn.setEnabled(True)
        self.rerun_failed_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self.on_run_finished:
            self.on_run_finished()

    def _create_suite(self) -> None:
        name = self.suite_name.text().strip()
        ids = [item.data(256) for item in self.cases_list.selectedItems()]
        if not name or not ids:
            QMessageBox.warning(self, "Missing Input", "Enter Suite Name and select at least one Test Case.")
            return
        self.suite_svc.create_suite(
            name,
            ids,
            stop_on_failure=self.stop_fail_chk.isChecked(),
            suite_type=self.suite_type_combo.currentText(),
            parallel=self.parallel_chk.isChecked(),
        )
        self.suite_name.clear()
        self.refresh()


class DatasetEditorDialog(QDialog):
    """Preview, edit cells, toggle row enable/disable, and save dataset rows."""

    def __init__(self, ds, ds_svc: DatasetService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ds = ds
        self.ds_svc = ds_svc
        self.rows = ds_svc.get_rows(ds, enabled_only=False)
        cols = list(dict.fromkeys(k for r in self.rows for k in r.keys() if k != "__enabled"))
        self._cols = cols or ["TEST_USERNAME", "TEST_PASSWORD", "EXPECTED_RESULT"]
        self.setWindowTitle(f"Dataset Editor — {ds.name} ({ds.source_type})")
        self.resize(780, 440)

        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, len(self._cols) + 1)
        self.table.setHorizontalHeaderLabels(["Enabled"] + self._cols)
        lay.addWidget(self.table)
        self._populate()

        btn_row = QHBoxLayout()
        add_b = QPushButton("Add Row")
        add_b.setObjectName("SecondaryButton")
        add_b.clicked.connect(self._add_row)
        del_b = QPushButton("Delete Row")
        del_b.setObjectName("DangerButton")
        del_b.clicked.connect(self._del_row)
        save_b = QPushButton("Save Dataset")
        save_b.setObjectName("PrimaryButton")
        save_b.clicked.connect(self._save)
        btn_row.addWidget(add_b)
        btn_row.addWidget(del_b)
        btn_row.addStretch()
        btn_row.addWidget(save_b)
        lay.addLayout(btn_row)

    def _populate(self) -> None:
        self.table.setRowCount(0)
        for row in self.rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            chk = QCheckBox()
            chk.setChecked(row.get("__enabled", True) is not False)
            self.table.setCellWidget(r, 0, chk)
            for c_idx, col in enumerate(self._cols, start=1):
                self.table.setItem(r, c_idx, QTableWidgetItem(str(row.get(col, ""))))

    def _add_row(self) -> None:
        self.rows.append({c: "" for c in self._cols})
        self._populate()

    def _del_row(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rows):
            self.rows.pop(r)
            self._populate()

    def _save(self) -> None:
        new_rows: list[dict[str, Any]] = []
        for r in range(self.table.rowCount()):
            chk = self.table.cellWidget(r, 0)
            entry: dict[str, Any] = {"__enabled": bool(chk.isChecked()) if chk else True}  # type: ignore[union-attr]
            for c_idx, col in enumerate(self._cols, start=1):
                item = self.table.item(r, c_idx)
                entry[col] = item.text() if item else ""
            new_rows.append(entry)
        self.ds_svc.save_dataset(self.ds.name, self.ds.source_type, new_rows)
        self.accept()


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
        ds_btn_row = QHBoxLayout()
        imp_btn = QPushButton(" Import Dataset File...")
        imp_btn.setObjectName("OutlinePurpleButton")
        imp_btn.setIcon(svg_icon("upload", "#ddd6fe", 15))
        imp_btn.clicked.connect(self._import_dataset)
        edit_ds_btn = QPushButton(" Preview / Edit")
        edit_ds_btn.setObjectName("SecondaryButton")
        edit_ds_btn.setIcon(svg_icon("edit", "#e2e8f0", 15))
        edit_ds_btn.clicked.connect(self._edit_dataset)
        ds_btn_row.addWidget(imp_btn)
        ds_btn_row.addWidget(edit_ds_btn)
        ds_lay.addLayout(ds_btn_row)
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

    def _open_rtm(self) -> None:
        from ui.screens.quality import RequirementsRTMDialog

        RequirementsRTMDialog(self.svc.db, self).exec()

    def _ai_generate_cases(self) -> None:
        title, ok = QInputDialog.getText(self, "AI Test Case Generator", "Feature / Requirement Title:")
        if not ok or not title.strip():
            return
        from ai.generation.test_generator import AITestCaseGenerator
        from ai.provider import OllamaAIProvider

        gen = AITestCaseGenerator(OllamaAIProvider())
        cases = gen.generate_from_requirement(title=title.strip(), url=self.url_in.text().strip())
        for c in cases:
            self.svc.create(
                name=c.name,
                instruction=c.instruction,
                expected_results=c.expected_results,
                url=self.url_in.text().strip(),
                priority=c.priority,
                test_type=c.test_type,
                lifecycle_status="Draft",
            )
        self.refresh()
        QMessageBox.information(self, "Generated", f"Created {len(cases)} Draft test cases for review.")

    def refresh(self) -> None:
        self._datasets = self.ds_svc.list_datasets()
        self._all_ds = [
            f"{ds.name} [{ds.source_type}] — {len(self.ds_svc.get_rows(ds))} rows"
            for ds in self._datasets
        ]
        self._filter_datasets(self.ds_search.text())
        self.cred_list.clear()
        for c in self.cred_mgr.list_aliases():
            self.cred_list.addItem(f"{c.alias} (user: {c.username}, secret: ***)")

    def _filter_datasets(self, query: str) -> None:
        q = query.strip().lower()
        self.ds_list.clear()
        self._filtered_ds = []
        for idx, item_txt in enumerate(getattr(self, "_all_ds", [])):
            if not q or q in item_txt.lower():
                self.ds_list.addItem(item_txt)
                if idx < len(getattr(self, "_datasets", [])):
                    self._filtered_ds.append(self._datasets[idx])

    def _edit_dataset(self) -> None:
        r = self.ds_list.currentRow()
        if not (0 <= r < len(getattr(self, "_filtered_ds", []))):
            QMessageBox.information(self, "Select Dataset", "Select a dataset first.")
            return
        DatasetEditorDialog(self._filtered_ds[r], self.ds_svc, self).exec()
        self.refresh()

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
        for fmt, ic in [("HTML", "code"), ("PDF", "file_text"), ("Excel", "test_data"), ("CSV", "list"), ("JUnit XML", "code")]:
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

    def _open_rtm(self) -> None:
        from ui.screens.quality import RequirementsRTMDialog

        RequirementsRTMDialog(self.svc.db, self).exec()

    def _ai_generate_cases(self) -> None:
        title, ok = QInputDialog.getText(self, "AI Test Case Generator", "Feature / Requirement Title:")
        if not ok or not title.strip():
            return
        from ai.generation.test_generator import AITestCaseGenerator
        from ai.provider import OllamaAIProvider

        gen = AITestCaseGenerator(OllamaAIProvider())
        cases = gen.generate_from_requirement(title=title.strip(), url=self.url_in.text().strip())
        for c in cases:
            self.svc.create(
                name=c.name,
                instruction=c.instruction,
                expected_results=c.expected_results,
                url=self.url_in.text().strip(),
                priority=c.priority,
                test_type=c.test_type,
                lifecycle_status="Draft",
            )
        self.refresh()
        QMessageBox.information(self, "Generated", f"Created {len(cases)} Draft test cases for review.")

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
        elif fmt == "CSV":
            out = self.exporter.export_csv(rep)
        elif fmt == "JUnit XML":
            out = self.exporter.export_junit_xml([rep])
        else:
            out = self.exporter.export_excel(rep)
        QMessageBox.information(self, "Exported", f"Saved {fmt} report to:\n{out}")
