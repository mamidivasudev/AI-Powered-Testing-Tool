"""Milestone 5 UI dialogs: Builds & Releases, Requirements & RTM, and Defects & Retesting."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from database.repositories.db import DatabaseManager
from services.defects.service import DEFECT_STATUSES, DefectService
from services.releases.service import BuildService
from services.requirements.service import RequirementService
from services.test_cases.service import TestCaseService


class BuildsDialog(QDialog):
    """Register application builds and compare results across builds."""

    def __init__(self, db: DatabaseManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.svc = BuildService(db)
        self.setWindowTitle("Application Builds & Cross-Build Comparison")
        self.resize(820, 480)

        lay = QVBoxLayout(self)
        form = QHBoxLayout()
        self.build_in = QLineEdit()
        self.build_in.setPlaceholderText("Build # (e.g. 1.0.2)")
        self.ver_in = QLineEdit()
        self.ver_in.setPlaceholderText("App Version")
        self.env_in = QLineEdit("Local")
        self.notes_in = QLineEdit()
        self.notes_in.setPlaceholderText("Release notes")
        reg_b = QPushButton("Register Build")
        reg_b.setObjectName("PrimaryButton")
        reg_b.clicked.connect(self._register)
        for w in (self.build_in, self.ver_in, self.env_in, self.notes_in, reg_b):
            form.addWidget(w)
        lay.addLayout(form)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["ID", "Build #", "Version", "Environment", "Date"])
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table)

        cmp_row = QHBoxLayout()
        self.prev_combo = QComboBox()
        self.curr_combo = QComboBox()
        cmp_b = QPushButton("Compare Builds")
        cmp_b.setObjectName("OutlinePurpleButton")
        cmp_b.clicked.connect(self._compare)
        cmp_row.addWidget(QLabel("Previous:"))
        cmp_row.addWidget(self.prev_combo, stretch=1)
        cmp_row.addWidget(QLabel("Current:"))
        cmp_row.addWidget(self.curr_combo, stretch=1)
        cmp_row.addWidget(cmp_b)
        lay.addLayout(cmp_row)
        self.refresh()

    def refresh(self) -> None:
        builds = self.svc.list_builds()
        self.table.setRowCount(0)
        self.prev_combo.clear()
        self.curr_combo.clear()
        for b in builds:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(b.id)))
            self.table.setItem(r, 1, QTableWidgetItem(b.build_number))
            self.table.setItem(r, 2, QTableWidgetItem(b.app_version))
            self.table.setItem(r, 3, QTableWidgetItem(b.environment_name))
            self.table.setItem(r, 4, QTableWidgetItem(b.deployment_date))
            self.prev_combo.addItem(b.build_number)
            self.curr_combo.addItem(b.build_number)

    def _register(self) -> None:
        bn = self.build_in.text().strip()
        if not bn:
            return
        self.svc.register_build(bn, app_version=self.ver_in.text(), environment_name=self.env_in.text(), release_notes=self.notes_in.text())
        self.build_in.clear()
        self.refresh()

    def _compare(self) -> None:
        p = self.prev_combo.currentText()
        c = self.curr_combo.currentText()
        if not p or not c:
            return
        res = self.svc.compare_builds(p, c)
        QMessageBox.information(
            self,
            f"Build Comparison: {p} -> {c}",
            f"Fixed: {len(res['fixed'])}\nRegressed: {len(res['regressed'])}\nPersisting Failures: {len(res['persisting'])}\nStable Passing: {len(res['stable'])}",
        )


class RequirementsRTMDialog(QDialog):
    """Manage Requirements, link Test Cases, and inspect Requirement Traceability Matrix."""

    def __init__(self, db: DatabaseManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.req_svc = RequirementService(db)
        self.tc_svc = TestCaseService(db)
        self.setWindowTitle("Requirements & Traceability Matrix (RTM)")
        self.resize(900, 520)

        lay = QVBoxLayout(self)
        tabs = QTabWidget()

        # Tab 1: Requirements
        req_tab = QWidget()
        rlay = QVBoxLayout(req_tab)
        add_row = QHBoxLayout()
        self.title_in = QLineEdit()
        self.title_in.setPlaceholderText("Requirement title...")
        self.mod_in = QLineEdit("General")
        add_b = QPushButton("Add Requirement")
        add_b.setObjectName("PrimaryButton")
        add_b.clicked.connect(self._add_req)
        imp_b = QPushButton("Import File...")
        imp_b.setObjectName("OutlinePurpleButton")
        imp_b.clicked.connect(self._import_req)
        link_b = QPushButton("Link to Test Case")
        link_b.setObjectName("SecondaryButton")
        link_b.clicked.connect(self._link_tc)
        for w in (self.title_in, self.mod_in, add_b, imp_b, link_b):
            add_row.addWidget(w)
        rlay.addLayout(add_row)

        self.req_table = QTableWidget(0, 5)
        self.req_table.setHorizontalHeaderLabels(["ID", "Code", "Title", "Module", "Status"])
        self.req_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        rlay.addWidget(self.req_table)
        tabs.addTab(req_tab, "Requirements")

        # Tab 2: RTM
        rtm_tab = QWidget()
        mlay = QVBoxLayout(rtm_tab)
        self.rtm_table = QTableWidget(0, 7)
        self.rtm_table.setHorizontalHeaderLabels(
            ["Code", "Title", "Linked Cases", "Passed", "Failed", "Open Defects", "Coverage"]
        )
        self.rtm_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        mlay.addWidget(self.rtm_table)
        tabs.addTab(rtm_tab, "Traceability Matrix (RTM)")

        lay.addWidget(tabs)
        self.refresh()

    def refresh(self) -> None:
        self._reqs = self.req_svc.list_all()
        self.req_table.setRowCount(0)
        for r in self._reqs:
            row = self.req_table.rowCount()
            self.req_table.insertRow(row)
            self.req_table.setItem(row, 0, QTableWidgetItem(str(r.id)))
            self.req_table.setItem(row, 1, QTableWidgetItem(r.req_code))
            self.req_table.setItem(row, 2, QTableWidgetItem(r.title))
            self.req_table.setItem(row, 3, QTableWidgetItem(r.module))
            self.req_table.setItem(row, 4, QTableWidgetItem(r.status))

        self.rtm_table.setRowCount(0)
        for item in self.req_svc.build_rtm():
            row = self.rtm_table.rowCount()
            self.rtm_table.insertRow(row)
            self.rtm_table.setItem(row, 0, QTableWidgetItem(item["req_code"]))
            self.rtm_table.setItem(row, 1, QTableWidgetItem(item["title"]))
            self.rtm_table.setItem(row, 2, QTableWidgetItem(str(item["linked_count"])))
            self.rtm_table.setItem(row, 3, QTableWidgetItem(str(item["passed"])))
            self.rtm_table.setItem(row, 4, QTableWidgetItem(str(item["failed"])))
            self.rtm_table.setItem(row, 5, QTableWidgetItem(str(item["open_defects"])))
            self.rtm_table.setItem(row, 6, QTableWidgetItem(item["coverage_status"]))

    def _add_req(self) -> None:
        if not self.title_in.text().strip():
            return
        self.req_svc.create(title=self.title_in.text(), module=self.mod_in.text())
        self.title_in.clear()
        self.refresh()

    def _import_req(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "Import Requirements", "", "Files (*.txt *.md *.csv *.json *.xlsx)")
        if path_str:
            self.req_svc.import_from_file(Path(path_str))
            self.refresh()

    def _link_tc(self) -> None:
        r = self.req_table.currentRow()
        if not (0 <= r < len(self._reqs)):
            return
        cases = self.tc_svc.list_all()
        if not cases:
            return
        items = [f"{c.id}: {c.name}" for c in cases]
        choice, ok = QInputDialog.getItem(self, "Link Test Case", "Test Case:", items, 0, False)
        if ok and choice:
            tc_id = int(choice.split(":", 1)[0])
            self.req_svc.link_test_case(self._reqs[r].id, tc_id)
            self.refresh()


class DefectsDialog(QDialog):
    """Defect Lifecycle and Retesting Workflow dialog."""

    def __init__(self, db: DatabaseManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.svc = DefectService(db)
        self.setWindowTitle("Defect Management & Retesting")
        self.resize(920, 520)

        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Code", "Title", "Severity", "Status", "Build", "Test Case ID", "Run ID"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table)

        btn_row = QHBoxLayout()
        new_b = QPushButton("New Defect")
        new_b.setObjectName("PrimaryButton")
        new_b.clicked.connect(self._create_manual)
        status_b = QPushButton("Change Status")
        status_b.setObjectName("SecondaryButton")
        status_b.clicked.connect(self._change_status)
        retest_b = QPushButton("Retest Linked Case")
        retest_b.setObjectName("OutlinePurpleButton")
        retest_b.clicked.connect(self._retest)
        for b in (new_b, status_b, retest_b):
            btn_row.addWidget(b)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        self.refresh()

    def refresh(self) -> None:
        self._defects = self.svc.list_all()
        self.table.setRowCount(0)
        for d in self._defects:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(d.defect_code))
            self.table.setItem(r, 1, QTableWidgetItem(d.title))
            self.table.setItem(r, 2, QTableWidgetItem(d.severity))
            self.table.setItem(r, 3, QTableWidgetItem(d.status))
            self.table.setItem(r, 4, QTableWidgetItem(d.build_number))
            self.table.setItem(r, 5, QTableWidgetItem(str(d.test_case_id or "")))
            self.table.setItem(r, 6, QTableWidgetItem(d.run_id))

    def _create_manual(self) -> None:
        title, ok = QInputDialog.getText(self, "New Defect", "Defect Title:")
        if ok and title.strip():
            self.svc.create(title=title.strip())
            self.refresh()

    def _change_status(self) -> None:
        r = self.table.currentRow()
        if not (0 <= r < len(self._defects)):
            return
        d = self._defects[r]
        st, ok = QInputDialog.getItem(self, "Defect Status", "New Status:", DEFECT_STATUSES, 0, False)
        if ok and st:
            self.svc.transition_status(d.id, st)
            self.refresh()

    def _retest(self) -> None:
        r = self.table.currentRow()
        if not (0 <= r < len(self._defects)):
            return
        d = self._defects[r]
        bn, ok = QInputDialog.getText(self, "Retest Defect", "Target Build Number:", text=d.build_number)
        if not ok:
            return
        try:
            res = self.svc.retest_defect(d.id, AgentOrchestrator(settings=AppSettings()), new_build_number=bn)
            QMessageBox.information(
                self,
                "Retest Complete",
                f"New Run: {res['new_run_id']}\nStatus: {res['new_status']}\nRecommendation: {res['recommendation']}",
            )
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Retest Error", str(exc))
