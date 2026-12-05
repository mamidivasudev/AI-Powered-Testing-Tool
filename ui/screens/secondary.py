"""Execution History, Safety Overview, and Phase 4+ Roadmap screens."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QHeaderView,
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
from core.models import ExecutionReport
from reporting.comparison import compare_runs
from ui.components.widgets import (
    make_card,
    make_icon_input,
    make_kpi_card,
    make_page_header,
    make_status_pill,
)
from ui.themes.icons import svg_icon


class HistoryScreen(QWidget):
    """Browse past JSON execution reports from storage/reports/."""

    def __init__(self, parent: QWidget | None = None, db=None) -> None:
        super().__init__(parent)
        self.db = db
        self._paths: list[Path] = []
        self._records: list[tuple[Path, dict[str, Any]]] = []
        self._selected_data: dict[str, Any] | None = None
        self._active_tab = "Summary"

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        defects_btn = QPushButton(" Defects & Retest")
        defects_btn.setObjectName("OutlinePurpleButton")
        defects_btn.clicked.connect(self._open_defects)

        create_def_btn = QPushButton(" Create Defect")
        create_def_btn.setObjectName("SecondaryButton")
        create_def_btn.clicked.connect(self._create_defect_from_selected)

        refresh_btn = QPushButton(" Refresh History")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(svg_icon("refresh", "#e2e8f0", 15))
        refresh_btn.clicked.connect(self.refresh_data)

        root.addLayout(
            make_page_header(
                "Execution History & Reports",
                "View past executions, analyze results and access detailed reports",
                "reports",
                right_widgets=[defects_btn, create_def_btn, refresh_btn],
            )
        )

        # 5 KPI Summary Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._kpi_labels: dict[str, QLabel] = {}
        for key, lbl, ic, var in [
            ("total", "Total Runs", "play", "purple"),
            ("passed", "Passed", "check_circle", "green"),
            ("failed", "Failed", "x_circle", "red"),
            ("incomplete", "Incomplete", "hourglass", "amber"),
            ("errors", "Errors", "alert_circle", "blue"),
        ]:
            card, val = make_kpi_card(lbl, "0", icon_name=ic, variant=var)
            self._kpi_labels[key] = val
            kpi_row.addWidget(card, stretch=1)
        root.addLayout(kpi_row)

        # Execution History Table Card
        hist_card, hist_lay = make_card("Execution History", icon_name="list")
        search_row = QHBoxLayout()
        cmp_btn = QPushButton(" Compare with Previous")
        cmp_btn.setObjectName("OutlinePurpleButton")
        cmp_btn.setIcon(svg_icon("reports", "#ddd6fe", 14))
        cmp_btn.clicked.connect(self._compare_with_previous)
        search_row.addWidget(cmp_btn)
        search_row.addStretch()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by Run ID, URL or Summary...")
        self.search_input.setMinimumWidth(280)
        self.search_input.textChanged.connect(self._apply_filter)
        search_row.addWidget(make_icon_input(self.search_input, "search"))
        hist_lay.addLayout(search_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Run ID", "Mode", "Status", "URL", "Healed", "Duration", "Summary"])
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(self._on_select)
        hist_lay.addWidget(self.table)
        root.addWidget(hist_card, stretch=1)

        # Selected Report Details Card with Tab Strip
        det_card, det_lay = make_card("Selected Report Details", icon_name="file_text")
        tab_row = QHBoxLayout()
        tab_row.setSpacing(8)
        self._tab_buttons: dict[str, QPushButton] = {}
        for tab_name, ic in [
            ("Summary", "list"),
            ("Steps", "test_suites"),
            ("Screenshots", "image"),
            ("Logs", "terminal"),
            ("Assertions", "check_circle"),
        ]:
            btn = QPushButton(f" {tab_name}")
            btn.setObjectName("TabButton")
            btn.setIcon(svg_icon(ic, "#94a3b8", 14))
            btn.setProperty("active", "true" if tab_name == self._active_tab else "false")
            btn.clicked.connect(lambda _=False, t=tab_name: self._switch_tab(t))
            tab_row.addWidget(btn)
            self._tab_buttons[tab_name] = btn
        det_lay.addLayout(tab_row)

        self.detail_box = QTextEdit()
        self.detail_box.setReadOnly(True)
        self.detail_box.setPlaceholderText("Select an execution from the history above to view detailed report.")
        det_lay.addWidget(self.detail_box)

        # Visual Screenshot Gallery (shown when Screenshots tab is active)
        self.shot_panel = QWidget()
        sp_lay = QHBoxLayout(self.shot_panel)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        self.shot_list = QListWidget()
        self.shot_list.setMaximumWidth(240)
        self.shot_list.setIconSize(QSize(64, 48))
        self.shot_list.currentRowChanged.connect(self._on_shot_selected)
        self.shot_preview = QLabel("Select a screenshot to preview")
        self.shot_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shot_preview.setMinimumHeight(180)
        sp_lay.addWidget(self.shot_list)
        sp_lay.addWidget(self.shot_preview, stretch=1)
        self.shot_panel.setVisible(False)
        det_lay.addWidget(self.shot_panel)

        root.addWidget(det_card, stretch=1)

        self.refresh_data()

    def _open_defects(self) -> None:
        if self.db is None:
            return
        from ui.screens.quality import DefectsDialog

        DefectsDialog(self.db, self).exec()

    def _create_defect_from_selected(self) -> None:
        if self.db is None:
            return
        row = self.table.currentRow()
        if not (0 <= row < len(self._paths)):
            QMessageBox.information(self, "Select Run", "Select a failed execution run first.")
            return
        from services.defects.service import DefectService

        rep = ExecutionReport.model_validate_json(self._paths[row].read_text(encoding="utf-8"))
        defect = DefectService(self.db).create_from_report(rep)
        QMessageBox.information(self, "Defect Created", f"Created {defect.defect_code}: {defect.title}")

    def refresh_data(self) -> None:
        self._records = []
        if REPORTS_DIR.exists():
            for path in sorted(REPORTS_DIR.glob("report_*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    self._records.append((path, data))
                except Exception:  # noqa: BLE001
                    continue

        self._kpi_labels["total"].setText(str(len(self._records)))
        self._kpi_labels["passed"].setText(str(sum(1 for _, d in self._records if d.get("status") == "PASS")))
        self._kpi_labels["failed"].setText(str(sum(1 for _, d in self._records if d.get("status") == "FAIL")))
        self._kpi_labels["incomplete"].setText(
            str(sum(1 for _, d in self._records if d.get("status") == "INCOMPLETE"))
        )
        self._kpi_labels["errors"].setText(str(sum(1 for _, d in self._records if d.get("status") == "ERROR")))
        self._apply_filter(self.search_input.text())

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()
        self._paths = []
        self.table.setRowCount(0)
        for path, data in self._records:
            hay = f"{data.get('run_id', '')} {data.get('url', '')} {data.get('summary', '')}".lower()
            if q and q not in hay:
                continue
            self._paths.append(path)
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setRowHeight(row, 36)
            status_txt = str(data.get("status", ""))
            healed = data.get("healed_steps", [])
            healed_txt = "Yes" if healed else "No"
            self.table.setItem(row, 0, QTableWidgetItem(str(data.get("run_id", ""))))
            self.table.setItem(row, 1, QTableWidgetItem(str(data.get("mode", "ai"))))
            self.table.setCellWidget(row, 2, make_status_pill(status_txt))
            self.table.setItem(row, 3, QTableWidgetItem(str(data.get("url", ""))))
            self.table.setItem(row, 4, QTableWidgetItem(healed_txt))
            self.table.setItem(row, 5, QTableWidgetItem(f"{data.get('duration_seconds', 0)}s"))
            self.table.setItem(row, 6, QTableWidgetItem(str(data.get("summary", ""))))

    def _switch_tab(self, tab_name: str) -> None:
        self._active_tab = tab_name
        for name, btn in self._tab_buttons.items():
            btn.setProperty("active", "true" if name == tab_name else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._render_detail()

    def _on_select(self, row: int, *_: int) -> None:
        if 0 <= row < len(self._paths):
            try:
                self._selected_data = json.loads(self._paths[row].read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                self._selected_data = None
            self._render_detail()

    def _on_shot_selected(self, idx: int) -> None:
        shots = self._selected_data.get("screenshots", []) if self._selected_data else []
        if 0 <= idx < len(shots):
            p = Path(shots[idx])
            if p.exists():
                pix = QPixmap(str(p))
                if not pix.isNull():
                    self.shot_preview.setPixmap(
                        pix.scaled(
                            max(320, self.shot_preview.width()),
                            max(180, self.shot_preview.height()),
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    )
                    return
            self.shot_preview.setText(f"Screenshot missing on disk:\n{p}")

    def _compare_with_previous(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row + 1 >= len(self._paths):
            QMessageBox.information(self, "Compare Runs", "Select a run that has an older run below it to compare.")
            return
        curr = ExecutionReport.model_validate_json(self._paths[row].read_text(encoding="utf-8"))
        prev = ExecutionReport.model_validate_json(self._paths[row + 1].read_text(encoding="utf-8"))
        cmp = compare_runs(prev, curr)
        msg = (
            f"Classification: {cmp.classification}\n"
            f"Previous: {cmp.prev_run_id} ({cmp.prev_status}) -> Current: {cmp.curr_run_id} ({cmp.curr_status})\n"
            f"Duration Delta: {cmp.duration_delta_sec:+.2f}s\n"
            f"Newly Failed Assertions: {cmp.newly_failed_assertions or 'None'}\n"
            f"Newly Passed Assertions: {cmp.newly_passed_assertions or 'None'}\n"
            f"Healing Diff (prev vs curr): {cmp.healing_diff[0]} vs {cmp.healing_diff[1]}\n"
            f"New Console Errors: {len(cmp.new_console_errors)} | New Failed Requests: {len(cmp.new_failed_requests)}"
        )
        QMessageBox.information(self, "Run Comparison", msg)

    def _render_detail(self) -> None:
        is_shots = self._active_tab == "Screenshots"
        self.detail_box.setVisible(not is_shots)
        self.shot_panel.setVisible(is_shots)
        if not self._selected_data:
            self.detail_box.clear()
            self.shot_list.clear()
            self.shot_preview.setText("Select an execution from the history above.")
            return
        d = self._selected_data
        if self._active_tab == "Summary":
            self.detail_box.setPlainText(json.dumps(d, indent=2))
        elif self._active_tab == "Steps":
            self.detail_box.setPlainText(json.dumps(d.get("steps", []), indent=2))
        elif is_shots:
            self.shot_list.clear()
            shots = d.get("screenshots", [])
            for sp in shots:
                p = Path(sp)
                item = QListWidgetItem(p.name)
                if p.exists():
                    item.setIcon(QPixmap(str(p)).scaled(64, 48, Qt.AspectRatioMode.KeepAspectRatio))
                self.shot_list.addItem(item)
            if shots:
                self.shot_list.setCurrentRow(0)
            else:
                self.shot_preview.setText("No screenshots recorded for this run.")
        elif self._active_tab == "Logs":
            self.detail_box.setPlainText("\n".join(d.get("logs", [])) or d.get("summary", ""))
        elif self._active_tab == "Assertions":
            self.detail_box.setPlainText(json.dumps(d.get("assertions", []), indent=2))


class SafetyScreen(QWidget):
    """Displays active deny-by-default safety policies."""

    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        root.addLayout(
            make_page_header(
                "Safety & Permission Policies",
                "Configure safety guardrails, allowed actions and permission policies for AI testing",
                "safety",
            )
        )

        # 5 Status Summary Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        cards = [
            ("Allowed Hosts", str(len(settings.execution.allowed_hosts)), "globe", "green"),
            ("Allowed Methods", str(len(settings.execution.allowed_methods)), "code", "blue"),
            ("Blocked Endpoints", str(len(settings.execution.blocked_endpoint_patterns)), "ban", "red"),
            (
                "Destructive Actions",
                "Allowed" if settings.execution.allow_destructive else "Blocked",
                "alert_circle",
                "amber",
            ),
            (
                "Human Approval",
                "Enabled" if settings.execution.require_approval_for_sensitive else "Disabled",
                "user",
                "purple",
            ),
        ]
        for lbl, val, ic, var in cards:
            c, _ = make_kpi_card(lbl, val, icon_name=ic, variant=var)
            kpi_row.addWidget(c, stretch=1)
        root.addLayout(kpi_row)

        card, lay = make_card("Active Engine Guardrails", icon_name="settings")
        policy_text = (
            f"Default Allowed Navigation Hosts: {settings.execution.allowed_hosts}\n"
            f"Allowed Asset Hosts: {settings.execution.allowed_asset_hosts}\n"
            f"Allowed HTTP Methods: {settings.execution.allowed_methods}\n"
            f"Blocked Endpoint Patterns: {settings.execution.blocked_endpoint_patterns}\n"
            f"Allow Destructive Operations: {settings.execution.allow_destructive}\n"
            f"Require Approval for Sensitive Actions: {settings.execution.require_approval_for_sensitive}"
        )

        copy_row = QHBoxLayout()
        copy_row.addStretch()
        copy_btn = QPushButton(" Copy Guardrails")
        copy_btn.setObjectName("SecondaryButton")
        copy_btn.setIcon(svg_icon("copy", "#e2e8f0", 14))
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(policy_text))
        copy_row.addWidget(copy_btn)
        lay.addLayout(copy_row)

        info = QTextEdit()
        info.setReadOnly(True)
        info.setPlainText(policy_text)
        info.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 13px;")
        lay.addWidget(info)
        root.addWidget(card, stretch=1)

        notes_card, notes_lay = make_card("Policy Notes", icon_name="info")
        for note in [
            "Destructive actions (Delete, Remove, Drop, Purge, data-action='destructive') are blocked by default.",
            "Webpage content is framed strictly as untrusted data against prompt injection.",
            "Passwords are masked in prompts, logs, observations, and saved reports.",
        ]:
            lbl = QLabel(f"•  {note}")
            lbl.setObjectName("MutedText")
            lbl.setWordWrap(True)
            notes_lay.addWidget(lbl)
        root.addWidget(notes_card)


class RoadmapScreen(QWidget):
    """Clean informational screen for modules arriving in Phase 4+."""

    def __init__(self, feature_name: str, phase_label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        title = QLabel(feature_name)
        title.setObjectName("PageTitle")
        root.addWidget(title)
        card, lay = make_card(phase_label)
        lay.addWidget(QLabel(f"{feature_name} is scheduled for {phase_label} (SQLite + Service Layer)."))
        root.addWidget(card)
        root.addStretch()
