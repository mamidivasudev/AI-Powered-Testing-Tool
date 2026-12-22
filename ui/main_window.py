"""Main PySide6 application window with sidebar navigation matching the 10 reference screens."""

from __future__ import annotations

import json
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings, STORAGE_DIR
from database.repositories.db import DatabaseManager
from services.projects.store import ProjectStore
from ui.components.widgets import SidebarWidget
from ui.screens.ai_testing import AITestingScreen
from ui.screens.dashboard import DashboardScreen
from ui.screens.projects import ProjectsScreen
from ui.screens.secondary import HistoryScreen, SafetyScreen
from ui.screens.settings import SettingsScreen
from ui.screens.test_management import ReportsScreen, TestCasesScreen, TestDataScreen, TestSuitesScreen
from ui.themes.icons import svg_icon, svg_pixmap
from ui.themes.styles import DARK_QSS, LIGHT_QSS


class MainWindow(QMainWindow):
    """RecordOnce AI PySide6 Desktop Shell."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        super().__init__()
        self.settings = settings or AppSettings()
        self.settings.ensure_storage_dirs()
        self.db = DatabaseManager()
        self.project_store = ProjectStore()

        self.setWindowTitle("AI Test Assistant — Autonomous Web Testing Platform")
        self.resize(1320, 840)

        root_widget = QWidget()
        root_widget.setObjectName("RootWidget")
        self.setCentralWidget(root_widget)

        outer = QHBoxLayout(root_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Left sidebar with subtle wave glow
        sidebar = SidebarWidget()
        sidebar.setFixedWidth(215)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(14, 18, 14, 18)
        side_lay.setSpacing(5)

        # Brand header (Robot icon + RecordOnce AI + subtitle)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.setContentsMargins(4, 0, 4, 14)

        robot_badge = QFrame()
        robot_badge.setFixedSize(36, 36)
        robot_badge.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7c3aed, stop:1 #4f46e5);"
            "border-radius: 10px; border: none;"
        )
        rb_lay = QVBoxLayout(robot_badge)
        rb_lay.setContentsMargins(0, 0, 0, 0)
        rb_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rb_ic = QLabel()
        rb_ic.setPixmap(svg_pixmap("robot", "#ffffff", 20))
        rb_lay.addWidget(rb_ic)
        brand_row.addWidget(robot_badge)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand = QLabel("AI Test Assistant")
        brand.setObjectName("BrandTitle")
        brand_sub = QLabel("Autonomous Web Testing")
        brand_sub.setObjectName("BrandSubtitle")
        brand_text.addWidget(brand)
        brand_text.addWidget(brand_sub)
        brand_row.addLayout(brand_text)
        brand_row.addStretch()
        side_lay.addLayout(brand_row)

        self.stack = QStackedWidget()
        self.dashboard = DashboardScreen(
            self.settings, self.project_store, on_quick_start=lambda: self.switch_to(1)
        )
        self.ai_testing = AITestingScreen(
            self.settings, self.project_store, on_run_finished=self._on_run_finished, db=self.db
        )
        self.projects = ProjectsScreen(
            self.project_store, on_changed=self._on_projects_changed, db=self.db
        )
        self.test_cases = TestCasesScreen(self.db, on_load_in_runner=self._load_case_in_runner)
        self.test_suites = TestSuitesScreen(
            self.db,
            settings=self.settings,
            on_run_finished=self._on_run_finished,
            project_store=self.project_store,
        )
        self.test_data = TestDataScreen(self.db)
        self.history = HistoryScreen(db=self.db)
        self.reports = ReportsScreen()
        self.safety = SafetyScreen(self.settings)
        self._ui_prefs_path = STORAGE_DIR / "ui_prefs.json"
        hidden_tabs = self._load_hidden_nav_tabs()
        nav_labels = [
            "Dashboard",
            "AI Test Assistant",
            "Projects",
            "Test Cases",
            "Test Suites",
            "Test Data",
            "History",
            "Reports",
            "Safety",
            "User Manual",
        ]
        self.settings_screen = SettingsScreen(
            self.settings,
            on_theme_change=self.apply_theme,
            db=self.db,
            on_master_reset=self._on_master_reset,
            nav_labels=nav_labels,
            hidden_nav_tabs=hidden_tabs,
            on_nav_visibility_change=self.set_nav_visibility,
        )

        from ui.screens.user_manual import ManualScreen
        self.user_manual = ManualScreen(self.settings, db=self.db)
        screens = [
            ("Dashboard", "dashboard", self.dashboard),
            ("AI Test Assistant", "ai_testing", self.ai_testing),
            ("Projects", "projects", self.projects),
            ("Test Cases", "test_cases", self.test_cases),
            ("Test Suites", "test_suites", self.test_suites),
            ("Test Data", "test_data", self.test_data),
            ("History", "history", self.history),
            ("Reports", "reports", self.reports),
            ("Safety", "safety", self.safety),
            ("Settings", "settings", self.settings_screen),
            ("User Manual", "reports", self.user_manual),
        ]

        self._nav_buttons: list[tuple[QPushButton, str]] = []
        self._nav_label_map: dict[str, QPushButton] = {}
        for idx, (label, icon_key, widget) in enumerate(screens):
            self.stack.addWidget(widget)
            btn = QPushButton(f"  {label}")
            btn.setObjectName("NavButton")
            btn.setIcon(svg_icon(icon_key, "#94a3b8", 17))
            btn.setIconSize(QSize(17, 17))
            btn.setVisible(label == "Settings" or label not in hidden_tabs)
            btn.clicked.connect(lambda _=False, i=idx: self.switch_to(i))
            side_lay.addWidget(btn)
            self._nav_buttons.append((btn, icon_key))
            self._nav_label_map[label] = btn

        side_lay.addStretch()
        outer.addWidget(sidebar)
        outer.addWidget(self.stack, stretch=1)

        self.apply_theme("Dark")
        self.switch_to(1)  # Open on AI Testing Assistant by default

    def switch_to(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for idx, (btn, icon_key) in enumerate(self._nav_buttons):
            is_active = idx == index
            btn.setProperty("active", "true" if is_active else "false")
            btn.setIcon(svg_icon(icon_key, "#ffffff" if is_active else "#94a3b8", 17))
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 1:
            self.ai_testing.reload_credentials()  # also refreshes datasets
            self.ai_testing.sync_with_db()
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

    def _load_case_in_runner(self, test_case_id: int, url: str, instruction: str, expected: str) -> None:
        self.ai_testing.load_test_case(test_case_id, url, instruction, expected)
        self.switch_to(1)

    def _on_projects_changed(self) -> None:
        self.ai_testing.reload_projects()
        self.dashboard.refresh_data()

    def _on_run_finished(self) -> None:
        self.dashboard.refresh_data()
        self.history.refresh_data()
        self.reports.refresh()

    def _load_hidden_nav_tabs(self) -> set[str]:
        try:
            if self._ui_prefs_path.exists():
                data = json.loads(self._ui_prefs_path.read_text(encoding="utf-8"))
                return {str(x) for x in data.get("hidden_nav_tabs", [])}
        except Exception:  # noqa: BLE001
            pass
        return set()

    def set_nav_visibility(self, label: str, visible: bool) -> None:
        if label == "Settings":
            return
        btn = self._nav_label_map.get(label)
        if btn is not None:
            btn.setVisible(visible)
        hidden = self._load_hidden_nav_tabs()
        if visible:
            hidden.discard(label)
        else:
            hidden.add(label)
        try:
            self._ui_prefs_path.parent.mkdir(parents=True, exist_ok=True)
            self._ui_prefs_path.write_text(
                json.dumps({"hidden_nav_tabs": sorted(hidden)}, indent=2),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            pass

    def _on_master_reset(self) -> None:
        self.projects.reload()
        self.ai_testing.reload_projects()
        self.ai_testing.reload_credentials()
        self.ai_testing.sync_with_db()  # clears the now-deleted active test case / recording / dropdown
        self.test_cases.refresh()
        self.test_suites.refresh()
        self.test_data.refresh()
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
        if self.user_manual.busy():
            self.user_manual.stop()
            event.ignore()
            return
        self.ai_testing.cleanup()
        self.test_suites.cleanup()
        super().closeEvent(event)


def launch_desktop_app(settings: AppSettings | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow(settings=settings)
    win.show()
    return app.exec()
