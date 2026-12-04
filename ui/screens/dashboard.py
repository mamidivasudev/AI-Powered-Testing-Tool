"""Dashboard screen matching the reference Dashboard UI."""

from __future__ import annotations

import json
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai.ollama.client import OllamaClient
from config.settings import AppSettings, REPORTS_DIR
from services.projects.store import ProjectStore
from ui.components.widgets import (
    DonutChartWidget,
    SparklineWidget,
    make_card,
    make_kpi_card,
    make_page_header,
    make_status_pill,
)
from ui.themes.icons import svg_icon


class DashboardScreen(QWidget):
    """Overview metrics, charts, server/browser health, and recent executions."""

    def __init__(
        self,
        settings: AppSettings,
        project_store: ProjectStore,
        on_quick_start: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.project_store = project_store
        self.on_quick_start = on_quick_start

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        refresh_btn = QPushButton(" Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(svg_icon("refresh", "#e2e8f0", 15))
        refresh_btn.setIconSize(QSize(15, 15))
        refresh_btn.clicked.connect(self.refresh_data)

        quick_btn = QPushButton(" Quick Start AI Testing")
        quick_btn.setObjectName("PrimaryButton")
        quick_btn.setIcon(svg_icon("ai_testing", "#ffffff", 15))
        quick_btn.setIconSize(QSize(15, 15))
        quick_btn.clicked.connect(self.on_quick_start)

        root.addLayout(
            make_page_header(
                "Dashboard",
                "Overview of projects, execution metrics, and system status",
                "dashboard",
                right_widgets=[refresh_btn, quick_btn],
            )
        )

        # Row 1: 6 KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.metric_labels: dict[str, QLabel] = {}
        kpis = [
            ("projects", "Total Projects", "projects", "purple"),
            ("executions", "Total Executions", "play", "blue"),
            ("passed", "Passed", "check_circle", "green"),
            ("failed", "Failed", "x_circle", "red"),
            ("incomplete", "Incomplete", "hourglass", "amber"),
            ("blocked", "Blocked", "ban", "slate"),
        ]
        for key, label, icon_name, variant in kpis:
            card, val = make_kpi_card(label, "0", icon_name=icon_name, variant=variant)
            self.metric_labels[key] = val
            kpi_row.addWidget(card, stretch=1)
        root.addLayout(kpi_row)

        # Row 2: Success Rate Donut + Avg Duration Sparkline + System Status
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        rate_card, rate_lay = make_card("Success Rate", icon_name="check_circle")
        rate_inner = QHBoxLayout()
        self.donut = DonutChartWidget()
        rate_inner.addWidget(self.donut)
        rate_legend = QVBoxLayout()
        rate_legend.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.metric_labels["rate"] = QLabel("0%")
        self.metric_labels["rate"].setObjectName("MetricValue")
        self.rate_detail_lbl = QLabel("0 Passed / 0 Failed")
        self.rate_detail_lbl.setObjectName("MutedText")
        rate_legend.addWidget(self.metric_labels["rate"])
        rate_legend.addWidget(self.rate_detail_lbl)
        rate_inner.addLayout(rate_legend)
        rate_lay.addLayout(rate_inner)
        mid_row.addWidget(rate_card, stretch=1)

        dur_card, dur_lay = make_card("Avg Duration", icon_name="clock")
        self.metric_labels["avg_time"] = QLabel("0s")
        self.metric_labels["avg_time"].setObjectName("MetricValue")
        self.sparkline = SparklineWidget()
        dur_lay.addWidget(self.metric_labels["avg_time"])
        dur_lay.addWidget(self.sparkline)
        mid_row.addWidget(dur_card, stretch=1)

        sys_card, sys_lay = make_card("System Status", icon_name="cpu")
        ai_row = QHBoxLayout()
        ai_lbl = QLabel("AI Server (Ollama)")
        ai_lbl.setObjectName("CardLabel")
        self.ai_status_pill = make_status_pill("READY")
        self.ai_status_lbl = QLabel("Not checked")
        self.ai_status_lbl.setObjectName("MutedText")
        check_ai_btn = QPushButton("Check")
        check_ai_btn.setObjectName("SecondaryButton")
        check_ai_btn.clicked.connect(self.check_ollama_status)
        ai_row.addWidget(ai_lbl)
        ai_row.addStretch()
        ai_row.addWidget(self.ai_status_pill)
        ai_row.addWidget(check_ai_btn)
        sys_lay.addLayout(ai_row)
        sys_lay.addWidget(self.ai_status_lbl)

        br_row = QHBoxLayout()
        br_lbl = QLabel(f"Playwright ({self.settings.execution.browser_type.title()})")
        br_lbl.setObjectName("CardLabel")
        br_pill = make_status_pill("READY")
        br_row.addWidget(br_lbl)
        br_row.addStretch()
        br_row.addWidget(br_pill)
        sys_lay.addLayout(br_row)
        sys_lay.addStretch()
        mid_row.addWidget(sys_card, stretch=1)

        root.addLayout(mid_row)

        # Row 3: Recent Executions Table
        hist_card, hist_lay = make_card("Recent Executions", icon_name="history")
        self.recent_table = QTableWidget(0, 5)
        self.recent_table.setHorizontalHeaderLabels(["Run ID", "Status", "Objective", "Duration", "Actions"])
        self.recent_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.recent_table.verticalHeader().setVisible(False)
        self.recent_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.recent_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hist_lay.addWidget(self.recent_table)
        root.addWidget(hist_card, stretch=1)

        self.refresh_data()

    def check_ollama_status(self) -> None:
        ok, msg = OllamaClient(self.settings.ollama).health_check()
        self.ai_status_lbl.setText(("ONLINE: " if ok else "OFFLINE: ") + msg)
        pill_lbl = self.ai_status_pill.findChild(QLabel, "StatusPill")
        if pill_lbl is not None:
            pill_lbl.setText("ONLINE" if ok else "OFFLINE")
            pill_lbl.setProperty("status", "PASS" if ok else "ERROR")
            pill_lbl.style().unpolish(pill_lbl)
            pill_lbl.style().polish(pill_lbl)

    def refresh_data(self) -> None:
        projects = self.project_store.load()
        self.metric_labels["projects"].setText(str(len(projects)))

        reports = []
        if REPORTS_DIR.exists():
            for path in sorted(REPORTS_DIR.glob("report_*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    reports.append(json.loads(path.read_text(encoding="utf-8")))
                except Exception:  # noqa: BLE001
                    continue

        total = len(reports)
        passed = sum(1 for r in reports if r.get("status") == "PASS")
        failed = sum(1 for r in reports if r.get("status") in ("FAIL", "ERROR"))
        blocked = sum(1 for r in reports if r.get("status") == "BLOCKED")
        incomplete = sum(1 for r in reports if r.get("status") == "INCOMPLETE")
        rate_num = (passed / total * 100) if total else 0.0
        rate = f"{rate_num:.0f}%"
        durations = [float(r.get("duration_seconds", 0)) for r in reports]
        avg_dur = f"{(sum(durations) / total):.1f}s" if total else "0s"

        self.metric_labels["executions"].setText(str(total))
        self.metric_labels["passed"].setText(str(passed))
        self.metric_labels["failed"].setText(str(failed))
        self.metric_labels["blocked"].setText(str(blocked))
        self.metric_labels["incomplete"].setText(str(incomplete))
        self.metric_labels["rate"].setText(rate)
        self.metric_labels["avg_time"].setText(avg_dur)
        self.donut.set_rate(rate_num)
        self.rate_detail_lbl.setText(f"{passed} Passed / {failed} Failed")
        if durations:
            self.sparkline.set_values(list(reversed(durations[:12])))

        self.recent_table.setRowCount(0)
        for rep in reports[:10]:
            row = self.recent_table.rowCount()
            self.recent_table.insertRow(row)
            self.recent_table.setRowHeight(row, 36)
            status_txt = str(rep.get("status", ""))
            self.recent_table.setItem(row, 0, QTableWidgetItem(str(rep.get("run_id", ""))))
            self.recent_table.setCellWidget(row, 1, make_status_pill(status_txt))
            self.recent_table.setItem(row, 2, QTableWidgetItem(str(rep.get("objective", ""))[:80]))
            self.recent_table.setItem(row, 3, QTableWidgetItem(f"{rep.get('duration_seconds', 0)}s"))
            self.recent_table.setItem(row, 4, QTableWidgetItem(str(rep.get("total_actions", 0))))
