"""Main PySide6 application window with sidebar navigation (matching user mockup)."""

from __future__ import annotations

import sys

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings
from database.repositories.db import DatabaseManager
from services.projects.store import ProjectStore
from ui.screens.ai_testing import AITestingScreen
from ui.screens.dashboard import DashboardScreen
from ui.screens.projects import ProjectsScreen
from ui.screens.secondary import HistoryScreen, SafetyScreen
from ui.screens.settings import SettingsScreen
from ui.screens.test_management import ReportsScreen, TestCasesScreen, TestDataScreen, TestSuitesScreen
from ui.themes.styles import DARK_QSS, LIGHT_QSS


class MainWindow(QMainWindow):
    """RecordOnce AI PySide6 Desktop Shell."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        super().__init__()
        self.settings = settings or AppSettings()
        self.settings.ensure_storage_dirs()
        self.db = DatabaseManager()
        self.project_store = ProjectStore()

        self.setWindowTitle("RecordOnce AI — Autonomous Web Testing Platform")
        self.resize(1280, 820)

        root_widget = QWidget()
        root_widget.setObjectName("RootWidget")
        self.setCentralWidget(root_widget)

        outer = QHBoxLayout(root_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Left sidebar
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(12, 18, 12, 18)
        side_lay.setSpacing(4)

        brand = QLabel("RecordOnce AI")
        brand.setObjectName("PageTitle")
        brand.setContentsMargins(8, 0, 8, 12)
        side_lay.addWidget(brand)

        self.stack = QStackedWidget()
        self.dashboard = DashboardScreen(
            self.settings, self.project_store, on_quick_start=lambda: self.switch_to(1)
        )
        self.ai_testing = AITestingScreen(
            self.settings, self.project_store, on_run_finished=self._on_run_finished, db=self.db
        )
        self.projects = ProjectsScreen(
            self.project_store, on_changed=self._on_projects_changed
        )
        self.test_cases = TestCasesScreen(self.db, on_load_in_runner=self._load_case_in_runner)
        self.test_suites = TestSuitesScreen(self.db, settings=self.settings, on_run_finished=self._on_run_finished)
        self.test_data = TestDataScreen(self.db)
        self.history = HistoryScreen()
        self.reports = ReportsScreen()
        self.safety = SafetyScreen(self.settings)
        self.settings_screen = SettingsScreen(self.settings, on_theme_change=self.apply_theme)

        screens = [
            ("Dashboard", self.dashboard),
            ("AI Testing", self.ai_testing),
            ("Projects", self.projects),
            ("Test Cases", self.test_cases),
            ("Test Suites", self.test_suites),
            ("Test Data", self.test_data),
            ("History", self.history),
            ("Reports", self.reports),
            ("Safety", self.safety),
            ("Settings", self.settings_screen),
        ]

        self._nav_buttons: list[QPushButton] = []
        for idx, (label, widget) in enumerate(screens):
            self.stack.addWidget(widget)
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.clicked.connect(lambda _=False, i=idx: self.switch_to(i))
            side_lay.addWidget(btn)
            self._nav_buttons.append(btn)

        side_lay.addStretch()
        outer.addWidget(sidebar)
        outer.addWidget(self.stack, stretch=1)

        self.apply_theme("Dark")
        self.switch_to(1)  # Open on AI Testing Assistant by default

    def switch_to(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for idx, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if idx == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 1:
            self.ai_testing.reload_credentials()
        if index == 0:
            self.dashboard.refresh_data()
        elif index == 3:
            self.test_cases.refresh()
        elif index == 4:
            self.test_suites.refresh()
        elif index == 5:
            self.test_data.refresh()
        elif index == 6:
            self.history.refresh_data()
        elif index == 7:
            self.reports.refresh()

    def _load_case_in_runner(self, url: str, instruction: str, expected: str) -> None:
        if url:
            self.ai_testing.url_input.setText(url)
        self.ai_testing.objective_input.setPlainText(instruction)
        self.ai_testing.expected_input.setText(expected)
        self.switch_to(1)

    def _on_projects_changed(self) -> None:
        self.ai_testing.reload_projects()
        self.dashboard.refresh_data()

    def _on_run_finished(self) -> None:
        self.dashboard.refresh_data()
        self.history.refresh_data()
        self.reports.refresh()

    def apply_theme(self, theme_name: str) -> None:
        app = QApplication.instance()
        qss = LIGHT_QSS if theme_name == "Light" else DARK_QSS
        if app is not None:
            app.setStyleSheet(qss)
        else:
            self.setStyleSheet(qss)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.ai_testing.cleanup()
        super().closeEvent(event)


def launch_desktop_app(settings: AppSettings | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow(settings=settings)
    win.show()
    return app.exec()
