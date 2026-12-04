"""Execution History, Safety Overview, and Phase 4+ Roadmap screens."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import (
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings, REPORTS_DIR
from ui.components.widgets import make_card


class HistoryScreen(QWidget):
    """Browse past JSON execution reports from storage/reports/."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._paths: list[Path] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        title = QLabel("Execution History & Reports")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        refresh_btn = QPushButton("Refresh History")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self.refresh_data)
        root.addWidget(refresh_btn)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Run ID", "Mode", "Status", "URL", "Healed", "Duration", "Summary"])
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.currentCellChanged.connect(self._on_select)
        root.addWidget(self.table, stretch=1)

        det_card, det_lay = make_card("Selected Report Details")
        self.detail_box = QTextEdit()
        self.detail_box.setReadOnly(True)
        det_lay.addWidget(self.detail_box)
        root.addWidget(det_card, stretch=1)

        self.refresh_data()

    def refresh_data(self) -> None:
        self._paths = []
        self.table.setRowCount(0)
        if not REPORTS_DIR.exists():
            return
        for path in sorted(REPORTS_DIR.glob("report_*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            self._paths.append(path)
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(str(data.get("run_id", ""))))
            self.table.setItem(row, 1, QTableWidgetItem(str(data.get("mode", "ai"))))
            self.table.setItem(row, 2, QTableWidgetItem(str(data.get("status", ""))))
            self.table.setItem(row, 3, QTableWidgetItem(str(data.get("url", ""))))
            self.table.setItem(row, 4, QTableWidgetItem(str(data.get("healed_steps", []))))
            self.table.setItem(row, 5, QTableWidgetItem(f"{data.get('duration_seconds', 0)}s"))
            self.table.setItem(row, 6, QTableWidgetItem(str(data.get("summary", ""))))

    def _on_select(self, row: int, *_: int) -> None:
        if 0 <= row < len(self._paths):
            self.detail_box.setPlainText(self._paths[row].read_text(encoding="utf-8"))


class SafetyScreen(QWidget):
    """Displays active deny-by-default safety policies."""

    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        title = QLabel("Safety & Permission Policies")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        card, lay = make_card("Active Engine Guardrails")
        info = QTextEdit()
        info.setReadOnly(True)
        info.setPlainText(
            f"Default Allowed Navigation Hosts: {settings.execution.allowed_hosts}\n"
            f"Allowed Asset Hosts: {settings.execution.allowed_asset_hosts}\n"
            f"Allowed HTTP Methods: {settings.execution.allowed_methods}\n"
            f"Blocked Endpoint Patterns: {settings.execution.blocked_endpoint_patterns}\n"
            f"Allow Destructive Operations: {settings.execution.allow_destructive}\n"
            f"Require Approval for Sensitive Actions: {settings.execution.require_approval_for_sensitive}\n\n"
            "• Destructive actions (Delete, Remove, Drop, Purge, data-action='destructive') are blocked by default.\n"
            "• Webpage content is framed strictly as untrusted data against prompt injection.\n"
            "• Passwords are masked in prompts, logs, observations, and saved reports."
        )
        lay.addWidget(info)
        root.addWidget(card, stretch=1)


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
