"""Dashboard screen (Section 8)."""

from __future__ import annotations

import json
from typing import Callable

from PySide6.QtWidgets import (
    QGridLayout,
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
from ui.components.widgets import make_card


class DashboardScreen(QWidget):
    """Overview metrics, server/browser health, and recent executions."""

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
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("Dashboard")
        title.setObjectName("PageTitle")
        top.addWidget(title)
        top.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh_data)
        top.addWidget(refresh_btn)

        quick_btn = QPushButton("Quick Start AI Testing")
        quick_btn.setObjectName("PrimaryButton")
        quick_btn.clicked.connect(self.on_quick_start)
        top.addWidget(quick_btn)
        root.addLayout(top)

        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(10)
        self.metric_labels: dict[str, QLabel] = {}
        kpis = [
            ("projects", "Total Projects"),
            ("executions", "Total Executions"),
            ("passed", "Passed"),
            ("failed", "Failed"),
            ("blocked", "Blocked"),
            ("incomplete", "Incomplete"),
            ("rate", "Success Rate"),
            ("avg_time", "Avg Duration"),
        ]
        for idx, (key, label) in enumerate(kpis):
            card, lay = make_card(label)
            val = QLabel("0")
            val.setObjectName("MetricValue")
            lay.addWidget(val)
            self.metric_labels[key] = val
            self.kpi_grid.addWidget(card, idx // 4, idx % 4)
        root.addLayout(self.kpi_grid)

        status_row = QHBoxLayout()
        ai_card, ai_lay = make_card("AI Server Status (Ollama)")
        self.ai_status_lbl = QLabel("Click Check Status")
        check_ai_btn = QPushButton("Check Status")
        check_ai_btn.setObjectName("SecondaryButton")
        check_ai_btn.clicked.connect(self.check_ollama_status)
        ai_lay.addWidget(self.ai_status_lbl)
        ai_lay.addWidget(check_ai_btn)
        status_row.addWidget(ai_card)

        br_card, br_lay = make_card("Browser Engine Status")
        br_lay.addWidget(QLabel(f"Playwright {self.settings.execution.browser_type.title()} — Ready"))
        status_row.addWidget(br_card)
        root.addLayout(status_row)

        hist_card, hist_lay = make_card("Recent Executions")
        self.recent_table = QTableWidget(0, 5)
        self.recent_table.setHorizontalHeaderLabels(["Run ID", "Status", "Objective", "Duration", "Actions"])
        self.recent_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hist_lay.addWidget(self.recent_table)
        root.addWidget(hist_card, stretch=1)

        self.refresh_data()

    def check_ollama_status(self) -> None:
        ok, msg = OllamaClient(self.settings.ollama).health_check()
        self.ai_status_lbl.setText(("ONLINE: " if ok else "OFFLINE: ") + msg)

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
        failed = sum(1 for r in reports if r.get("status") == "FAIL")
        blocked = sum(1 for r in reports if r.get("status") == "BLOCKED")
        incomplete = sum(1 for r in reports if r.get("status") == "INCOMPLETE")
        rate = f"{(passed / total * 100):.0f}%" if total else "0%"
        avg_dur = f"{(sum(float(r.get('duration_seconds', 0)) for r in reports) / total):.1f}s" if total else "0s"

        self.metric_labels["executions"].setText(str(total))
        self.metric_labels["passed"].setText(str(passed))
        self.metric_labels["failed"].setText(str(failed))
        self.metric_labels["blocked"].setText(str(blocked))
        self.metric_labels["incomplete"].setText(str(incomplete))
        self.metric_labels["rate"].setText(rate)
        self.metric_labels["avg_time"].setText(avg_dur)

        self.recent_table.setRowCount(0)
        for rep in reports[:10]:
            row = self.recent_table.rowCount()
            self.recent_table.insertRow(row)
            self.recent_table.setItem(row, 0, QTableWidgetItem(str(rep.get("run_id", ""))))
            self.recent_table.setItem(row, 1, QTableWidgetItem(str(rep.get("status", ""))))
            self.recent_table.setItem(row, 2, QTableWidgetItem(str(rep.get("objective", ""))[:80]))
            self.recent_table.setItem(row, 3, QTableWidgetItem(f"{rep.get('duration_seconds', 0)}s"))
            self.recent_table.setItem(row, 4, QTableWidgetItem(str(rep.get("total_actions", 0))))
