"""AI Testing Assistant screen matching the user's dark-theme mockup (Sections 11, 34)."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings, STORAGE_DIR
from core.agent.orchestrator import AgentOrchestrator
from core.approvals.intervention import InterventionOutcome, InterventionRequest
from core.credentials.manager import CredentialManager
from core.models import ApprovalDecision, ApprovalRequest, AssertionSpec, ExecutionReport, ExecutionStatus, Recording
from core.planner.planner import TestPlanner
from core.recording.manual_recorder import ManualRecorder
from core.replay.engine import ReplayEngine
from core.safety.policy import SafetyPolicyEngine
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from services.datasets.service import DatasetService
from services.defects.service import DefectService
from services.projects.store import ProjectProfile, ProjectStore
from services.recordings.service import RecordingService
from services.test_cases.service import TestCaseService
from ui.components.widgets import (
    ApprovalDialog,
    InterventionDialog,
    make_card,
    make_icon_input,
    make_kpi_card,
    make_page_header,
)
from ui.themes.icons import svg_icon


class _RunSignals(QObject):
    log = Signal(str)
    event = Signal(dict)
    finished = Signal(object)
    approval_needed = Signal(object)
    intervention_needed = Signal(object)


class _RecSignals(QObject):
    step_count = Signal(int)
    error = Signal(str)


class AITestingScreen(QWidget):
    """Primary autonomous testing workspace."""

    def __init__(
        self,
        settings: AppSettings,
        project_store: ProjectStore,
        on_run_finished: Callable[[], None] | None = None,
        parent: QWidget | None = None,
        db: DatabaseManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.project_store = project_store
        self.db = db
        self.cred_mgr = CredentialManager(db) if db is not None else None
        self._worker_thread: threading.Thread | None = None
        self._running = False
        self._url_dirty = False  # becomes True once the user types in the URL box
        self._active_project = ""
        self._active_env = ""
        self._active_test_case_id: int | None = None
        self._active_recording: Recording | None = None
        self._last_report: ExecutionReport | None = None
        self.on_run_finished = on_run_finished
        self._projects: list[ProjectProfile] = []
        self._demo_server: HMSDemoServer | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._approval_lock = threading.Event()
        self._approval_result = ApprovalDecision.REJECT
        self._intervention_lock = threading.Event()
        self._intervention_result = InterventionOutcome.CANCELLED
        self._signals = _RunSignals()
        self._signals.log.connect(self._on_log)
        self._signals.event.connect(self._on_event)
        self._signals.finished.connect(self._on_finished)
        self._signals.approval_needed.connect(self._on_approval_prompt)
        self._signals.intervention_needed.connect(self._on_intervention_prompt)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        container = QWidget()
        scroll.setWidget(container)
        outer_layout.addWidget(scroll)

        root = QVBoxLayout(container)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)

        self.discover_btn = discover_btn = QPushButton(" Discover App")
        discover_btn.setObjectName("SecondaryButton")
        discover_btn.clicked.connect(self._discover_app)

        self.explore_btn = explore_btn = QPushButton(" Auto Explore Menus")
        explore_btn.setObjectName("SecondaryButton")
        explore_btn.setToolTip("Log in automatically and visit every menu & tab to check for errors")
        explore_btn.clicked.connect(self._run_exploratory)

        preset_btn = QPushButton(" Load Local Preset")
        preset_btn.setObjectName("OutlinePurpleButton")
        preset_btn.setIcon(svg_icon("file_text", "#ddd6fe", 15))
        preset_btn.clicked.connect(self._load_local_preset)

        demo_btn = QPushButton(" Load Local HMS Demo")
        demo_btn.setObjectName("SecondaryButton")
        demo_btn.setIcon(svg_icon("play", "#e2e8f0", 15))
        demo_btn.clicked.connect(self._load_local_hms_demo)

        root.addLayout(
            make_page_header(
                "AI Test Assistant",
                "Autonomous, recorded, and hybrid web test execution",
                "robot",
                right_widgets=[discover_btn, explore_btn, preset_btn, demo_btn],
            )
        )

        # Unified Test Configuration card
        cfg_card, cfg_lay = make_card("Test Configuration", icon_name="settings")

        pe_row = QHBoxLayout()
        pe_row.setSpacing(10)
        self.project_combo = QComboBox()
        self.project_combo.currentIndexChanged.connect(self._on_project_changed)
        self.env_combo = QComboBox()
        self.env_combo.currentIndexChanged.connect(self._on_env_changed)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("http://127.0.0.1:8000/login")
        self.url_input.textEdited.connect(lambda _t: setattr(self, "_url_dirty", True))

        for lbl_txt, w, ic, st in [
            ("Project", self.project_combo, "projects", 1),
            ("Environment", self.env_combo, "globe", 1),
            ("Application URL", self.url_input, "globe", 2),
        ]:
            col = QVBoxLayout()
            col.setSpacing(3)
            lbl = QLabel(lbl_txt)
            lbl.setObjectName("CardLabel")
            col.addWidget(lbl)
            col.addWidget(make_icon_input(w, ic))
            pe_row.addLayout(col, stretch=st)
        cfg_lay.addLayout(pe_row)

        obj_lbl = QLabel("What do you want to test?")
        obj_lbl.setObjectName("CardLabel")
        cfg_lay.addWidget(obj_lbl)
        self.objective_input = QTextEdit()
        self.objective_input.setMaximumHeight(54)
        self.objective_input.setPlainText(
            "Log in with {{TEST_USERNAME}} and {{TEST_PASSWORD}} and verify Welcome to HMS Dashboard is visible."
        )
        cfg_lay.addWidget(self.objective_input)

        opts_row = QHBoxLayout()
        opts_row.setSpacing(8)
        self.expected_input = QLineEdit("Welcome to HMS Dashboard")
        self.expected_input.setPlaceholderText("Optional (leave blank for AI planning, or | separated)")
        self.user_input = QLineEdit()
        self.user_input.setPlaceholderText("TEST_USERNAME")
        self.pass_input = QLineEdit()
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_input.setPlaceholderText("TEST_PASSWORD")
        self._pass_eye_act = self.pass_input.addAction(
            svg_icon("eye", "#94a3b8", 15), QLineEdit.ActionPosition.TrailingPosition
        )
        self._pass_eye_act.setToolTip("Show password")
        self._pass_eye_act.triggered.connect(self._toggle_pass_visibility)
        self.headless_chk = QCheckBox("Headless")
        self.approval_chk = QCheckBox("Approve Sensitive")
        opts_row.addWidget(QLabel("Expected:"))
        opts_row.addWidget(make_icon_input(self.expected_input, "check_circle"), stretch=2)
        opts_row.addWidget(QLabel("User:"))
        opts_row.addWidget(make_icon_input(self.user_input, "user"), stretch=1)
        opts_row.addWidget(QLabel("Pass:"))
        opts_row.addWidget(make_icon_input(self.pass_input, "lock"), stretch=1)
        opts_row.addWidget(self.headless_chk)
        opts_row.addWidget(self.approval_chk)
        cfg_lay.addLayout(opts_row)

        # Saved credentials (OS keyring) + optional reusable login session
        cred_row = QHBoxLayout()
        cred_row.setSpacing(8)
        self.cred_combo = QComboBox()
        self.cred_combo.addItem("(use User/Pass fields above)", "")
        if self.cred_mgr is not None:
            try:
                for c in self.cred_mgr.list_aliases():
                    self.cred_combo.addItem(f"{c.alias} (keyring)", c.alias)
            except Exception:  # noqa: BLE001
                pass
        self.session_input = QLineEdit()
        self.session_input.setPlaceholderText("Optional session name (reuse login cookies between runs)")
        self.dataset_combo = QComboBox()
        self.dataset_combo.addItem("(no dataset)", None)
        cred_row.addWidget(QLabel("Saved credential:"))
        cred_row.addWidget(make_icon_input(self.cred_combo, "key"), stretch=1)
        cred_row.addWidget(QLabel("Dataset:"))
        cred_row.addWidget(make_icon_input(self.dataset_combo, "test_data"), stretch=1)
        cred_row.addWidget(QLabel("Session:"))
        cred_row.addWidget(make_icon_input(self.session_input, "tag"), stretch=1)
        cfg_lay.addLayout(cred_row)

        # Auto Explore Menus options
        explore_row = QHBoxLayout()
        explore_row.setSpacing(12)
        self.deep_chk = QCheckBox("Auto Explore: also test forms")
        self.deep_chk.setToolTip(
            "On every screen: empty submit, malformed e-mail/URL/number, and search/GET forms with sample data.\n"
            "Delete/cleanup, password and file-upload forms are never touched."
        )
        self.submit_chk = QCheckBox("...and submit sample data to POST forms (creates test records)")
        self.submit_chk.setToolTip(
            "Fills required fields with clearly synthetic values and submits. Use only on test environments.\n"
            "Ignored for read-only environments (e.g. Production)."
        )
        self.submit_chk.setEnabled(False)
        self.deep_chk.toggled.connect(self._on_deep_toggled)
        self.interact_chk = QCheckBox("Auto Explore: also try buttons && filters (nothing is saved)")
        self.interact_chk.setToolTip(
            "Opens Add/Edit/View pop-ups, tries search boxes and filter dropdowns, then closes them.\n"
            "Never clicks Save/Delete/Export/Approve; data-changing requests are blocked in the browser."
        )
        self.interact_chk.toggled.connect(lambda _on: self._on_deep_toggled(self.deep_chk.isChecked()))
        explore_row.addWidget(self.interact_chk)
        explore_row.addWidget(self.deep_chk)
        explore_row.addWidget(self.submit_chk)
        explore_row.addStretch()
        cfg_lay.addLayout(explore_row)

        # Record & Replay controls row
        rr_row = QHBoxLayout()
        rr_row.setSpacing(10)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Auto (Replay if recorded)", "auto")
        self.mode_combo.addItem("AI only", "ai")
        self.mode_combo.addItem("Replay only", "replay")
        self.mode_combo.currentIndexChanged.connect(lambda _idx: self._refresh_rec_badge())
        self.save_rec_chk = QCheckBox("Save as recording after PASS")
        self.save_rec_chk.setChecked(True)
        self.record_btn = QPushButton(" Record manually")
        self.record_btn.setObjectName("OutlinePurpleButton")
        self.record_btn.setIcon(svg_icon("record", "#f43f5e", 15))
        self.record_btn.clicked.connect(self._start_manual_record)
        self.saved_rec_combo = QComboBox()
        self.saved_rec_combo.setMinimumWidth(190)
        self.saved_rec_combo.currentIndexChanged.connect(self._on_saved_recording_selected)
        self.del_rec_btn = QPushButton()
        self.del_rec_btn.setObjectName("SecondaryButton")
        self.del_rec_btn.setIcon(svg_icon("trash", "#f43f5e", 15))
        self.del_rec_btn.setFixedSize(30, 30)
        self.del_rec_btn.setToolTip("Delete selected saved recording")
        self.del_rec_btn.clicked.connect(self._delete_selected_recording)
        self.manage_rec_btn = QPushButton(" Select All / Delete")
        self.manage_rec_btn.setObjectName("SecondaryButton")
        self.manage_rec_btn.setIcon(svg_icon("list", "#cbd5e1", 14))
        self.manage_rec_btn.setToolTip("Select all or multiple saved recordings to delete")
        self.manage_rec_btn.clicked.connect(self._manage_saved_recordings)
        self.rec_badge = QLabel("Recording: none")
        self.rec_badge.setObjectName("CardLabel")
        rr_row.addWidget(QLabel("Mode:"))
        rr_row.addWidget(self.mode_combo)
        rr_row.addWidget(self.save_rec_chk)
        rr_row.addWidget(self.record_btn)
        rr_row.addWidget(QLabel("Saved:"))
        rr_row.addWidget(self.saved_rec_combo, stretch=1)
        rr_row.addWidget(self.del_rec_btn)
        rr_row.addWidget(self.manage_rec_btn)
        rr_row.addWidget(self.rec_badge)
        cfg_lay.addLayout(rr_row)
        root.addWidget(cfg_card)
        self._refresh_saved_recordings()

        # Action buttons (Start AI Testing + Generate Plan + Pause + Stop)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.start_btn = QPushButton(" Start AI Testing")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.setIcon(svg_icon("play", "#ffffff", 16))
        self.start_btn.setIconSize(QSize(16, 16))
        self.start_btn.clicked.connect(self._start_testing)

        self.plan_btn = QPushButton(" Generate Plan")
        self.plan_btn.setObjectName("OutlinePurpleButton")
        self.plan_btn.setIcon(svg_icon("file_text", "#ddd6fe", 15))
        self.plan_btn.clicked.connect(self._preview_plan)

        self.pause_btn = QPushButton(" Pause")
        self.pause_btn.setObjectName("SecondaryButton")
        self.pause_btn.setIcon(svg_icon("pause", "#e2e8f0", 15))
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._toggle_pause)

        self.stop_btn = QPushButton(" Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setIcon(svg_icon("stop", "#fecdd3", 15))
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_testing)

        btn_row.addWidget(self.start_btn, stretch=4)
        btn_row.addWidget(self.plan_btn, stretch=1)
        btn_row.addWidget(self.pause_btn, stretch=1)
        btn_row.addWidget(self.stop_btn, stretch=1)
        root.addLayout(btn_row)

        # LIVE EXECUTION timeline + Live Screenshot Viewer
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setMinimumHeight(250)
        exec_card, exec_lay = make_card("Live Execution", icon_name="terminal")
        self.timeline_list = QListWidget()
        exec_lay.addWidget(self.timeline_list)
        self.live_status_lbl = QLabel("Ready")
        self.live_status_lbl.setObjectName("MutedText")
        exec_lay.addWidget(self.live_status_lbl)
        split.addWidget(exec_card)

        shot_card, shot_lay = make_card("Live Screenshot & Logs", icon_name="image")
        self.screenshot_lbl = QLabel("No screenshot yet")
        self.screenshot_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screenshot_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.screenshot_lbl.setMinimumSize(260, 140)
        shot_lay.addWidget(self.screenshot_lbl, stretch=2)
        self.logs_box = QTextEdit()
        self.logs_box.setReadOnly(True)
        self.logs_box.setMinimumHeight(90)
        shot_lay.addWidget(self.logs_box, stretch=1)
        split.addWidget(shot_card)
        split.setSizes([520, 420])
        root.addWidget(split, stretch=1)

        # Auto-shown Failure & Bug Diagnosis card when a run does not PASS
        self.bug_card, bug_lay = make_card("Failure & Bug Details", icon_name="safety")
        self.bug_summary_lbl = QLabel("")
        self.bug_summary_lbl.setWordWrap(True)
        self.bug_summary_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bug_lay.addWidget(self.bug_summary_lbl)
        bug_btn_row = QHBoxLayout()
        self.log_bug_btn = QPushButton(" Log Bug")
        self.log_bug_btn.setObjectName("DangerButton")
        self.log_bug_btn.setIcon(svg_icon("safety", "#fecdd3", 14))
        self.log_bug_btn.clicked.connect(self._log_bug_from_last_run)
        self.copy_bug_btn = QPushButton(" Copy Bug Report")
        self.copy_bug_btn.setObjectName("SecondaryButton")
        self.copy_bug_btn.setIcon(svg_icon("file_text", "#e2e8f0", 14))
        self.copy_bug_btn.clicked.connect(self._copy_bug_report)
        bug_btn_row.addWidget(self.log_bug_btn)
        bug_btn_row.addWidget(self.copy_bug_btn)
        bug_btn_row.addStretch()
        bug_lay.addLayout(bug_btn_row)
        self.bug_card.setVisible(False)
        root.addWidget(self.bug_card)

        # Bottom gradient-tinted metric cards (Actions, Assertions, Duration)
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        a_card, self.actions_val = make_kpi_card("Actions", "0", icon_name="ai_testing", variant="purple")
        as_card, self.assertions_val = make_kpi_card("Assertions", "0/0", icon_name="check_circle", variant="green")
        d_card, self.duration_val = make_kpi_card("Duration", "0s", icon_name="clock", variant="blue")
        kpi_row.addWidget(a_card, stretch=1)
        kpi_row.addWidget(as_card, stretch=1)
        kpi_row.addWidget(d_card, stretch=1)
        root.addLayout(kpi_row)

        self.reload_projects()

    def reload_credentials(self) -> None:
        """Refresh the saved-credential dropdown (call after credentials change on the Test Data screen)."""
        if self.cred_mgr is None:
            return
        current = self.cred_combo.currentData()
        self.cred_combo.clear()
        self.cred_combo.addItem("(use User/Pass fields above)", "")
        try:
            for c in self.cred_mgr.list_aliases():
                self.cred_combo.addItem(f"{c.alias} (keyring)", c.alias)
        except Exception:  # noqa: BLE001
            pass
        idx = self.cred_combo.findData(current)
        self.cred_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.reload_datasets()

    def reload_datasets(self) -> None:
        if self.db is None:
            return
        cur_id = self.dataset_combo.currentData().id if self.dataset_combo.currentData() is not None else None
        self.dataset_combo.clear()
        self.dataset_combo.addItem("(no dataset)", None)
        try:
            for ds in DatasetService(self.db).list_datasets():
                self.dataset_combo.addItem(f"{ds.name} [{ds.source_type}]", ds)
        except Exception:  # noqa: BLE001
            pass
        if cur_id is not None:
            for i in range(1, self.dataset_combo.count()):
                if self.dataset_combo.itemData(i).id == cur_id:
                    self.dataset_combo.setCurrentIndex(i)
                    break

    def reload_projects(self) -> None:
        prev_project = self.project_combo.currentText()
        prev_env = self.env_combo.currentText()
        self._projects = self.project_store.load()
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        for proj in self._projects:
            self.project_combo.addItem(proj.name)
        keep_idx = max(self.project_combo.findText(prev_project), 0) if prev_project else 0
        self.project_combo.setCurrentIndex(keep_idx)
        self.project_combo.blockSignals(False)
        self._on_project_changed(keep_idx)
        env_idx = self.env_combo.findText(prev_env) if prev_env else -1
        if env_idx > 0:
            self.env_combo.setCurrentIndex(env_idx)

    def sync_with_db(self) -> None:
        """Drop references to test cases/recordings deleted elsewhere (Test Cases screen, Master Reset)."""
        if self.db is not None and self._active_test_case_id is not None:
            if TestCaseService(self.db).get(self._active_test_case_id) is None:
                self._active_test_case_id = None
                self._active_recording = None
            else:
                self._active_recording = RecordingService(self.db).get_active(self._active_test_case_id)
        self._refresh_saved_recordings()
        self._refresh_rec_badge()

    def _set_running(self, running: bool) -> None:
        """Single source of truth for run-related button state (prevents overlapping browser sessions)."""
        self._running = running
        for btn in (self.start_btn, self.plan_btn, self.explore_btn, self.discover_btn, self.record_btn):
            btn.setEnabled(not running)
        self.pause_btn.setEnabled(running)
        self.stop_btn.setEnabled(running)
        self.deep_chk.setEnabled(not running)
        self.interact_chk.setEnabled(not running)
        self.submit_chk.setEnabled(
            self.deep_chk.isChecked() and not self.interact_chk.isChecked() and not running
        )
        if running:
            self.pause_btn.setText("Pause")

    def _demo_host_for(self, url: str) -> str:
        """host:port of `url` only if it is exactly the built-in demo server's origin (no prefix matching)."""
        if self._demo_server is None:
            return ""
        try:
            a, b = urlsplit(url), urlsplit(self._demo_server.base_url)
            if a.scheme == b.scheme and a.hostname == b.hostname and a.port == b.port:
                return f"{a.hostname}:{a.port}" if a.port else str(a.hostname)
        except ValueError:
            pass
        return ""

    def _current_password_secrets(self) -> dict[str, str]:
        """Known password values (saved credential or the Pass field) so a recording can never contain them."""
        secrets: dict[str, str] = {}
        alias = self.cred_combo.currentData() or ""
        if alias and self.cred_mgr is not None:
            try:
                secrets.update(self.cred_mgr.get_secrets_for_alias(alias))
            except Exception:  # noqa: BLE001
                pass
        if self.pass_input.text():
            secrets.setdefault("TEST_PASSWORD", self.pass_input.text())
        return {k: v for k, v in secrets.items() if "PASSWORD" in k.upper() and v}

    def _scoped_settings(self, url: str) -> tuple[AppSettings, str, str]:
        """Per-run settings scoped to the selected environment's host allow-lists and safety flags."""
        run_settings = AppSettings(
            ollama=self.settings.ollama.model_copy(),
            execution=self.settings.execution.model_copy(),
        )
        run_settings.execution.headless = self.headless_chk.isChecked()
        project_name = self._active_project or "Default"
        env_name = self._active_env or "Local"
        p_idx = self.project_combo.currentIndex()
        e_idx = self.env_combo.currentIndex()
        if 0 <= p_idx < len(self._projects) and 0 <= e_idx < len(self._projects[p_idx].environments):
            env = self._projects[p_idx].environments[e_idx]
            hosts = list(env.allowed_hosts)
            if demo_host := self._demo_host_for(url):
                hosts.append(demo_host)
            run_settings.execution.allowed_hosts = list(dict.fromkeys(hosts))
            run_settings.execution.allowed_asset_hosts = list(
                dict.fromkeys([*self.settings.execution.allowed_asset_hosts, *env.allowed_asset_hosts])
            )
            run_settings.execution.read_only = env.read_only
            run_settings.execution.allow_destructive = env.allow_destructive and not env.read_only
            project_name = self._projects[p_idx].name
            env_name = env.name
        return run_settings, project_name, env_name

    def _on_deep_toggled(self, checked: bool) -> None:
        allowed = checked and not self.interact_chk.isChecked()  # "nothing is saved" excludes submitting data
        self.submit_chk.setEnabled(allowed and not self._running)
        if not allowed:
            self.submit_chk.setChecked(False)

    def _toggle_pass_visibility(self) -> None:
        showing = self.pass_input.echoMode() == QLineEdit.EchoMode.Password
        self.pass_input.setEchoMode(
            QLineEdit.EchoMode.Normal if showing else QLineEdit.EchoMode.Password
        )
        self._pass_eye_act.setIcon(svg_icon("eye_off" if showing else "eye", "#94a3b8", 15))
        self._pass_eye_act.setToolTip("Hide password" if showing else "Show password")

    def _on_project_changed(self, idx: int) -> None:
        self.env_combo.blockSignals(True)
        self.env_combo.clear()
        if 0 <= idx < len(self._projects):
            for env in self._projects[idx].environments:
                self.env_combo.addItem(env.name)
        self.env_combo.blockSignals(False)
        self._on_env_changed(0)

    def _on_env_changed(self, env_idx: int) -> None:
        p_idx = self.project_combo.currentIndex()
        if 0 <= p_idx < len(self._projects) and 0 <= env_idx < len(self._projects[p_idx].environments):
            env = self._projects[p_idx].environments[env_idx]
            # Follow the environment unless the user typed their own URL.
            if not self._url_dirty or not self.url_input.text().strip():
                self.url_input.setText(env.base_url)
                self._url_dirty = False
            self.approval_chk.setChecked(env.require_approval_for_sensitive)

    def _load_local_preset(self) -> None:
        preset_path = STORAGE_DIR / "local_preset.json"
        if not preset_path.exists():
            QMessageBox.information(
                self,
                "No Local Preset",
                f"Create {preset_path} to store local test presets (gitignored).",
            )
            return
        try:
            data = json.loads(preset_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Invalid Local Preset", f"Could not read {preset_path.name}: {exc}")
            return
        self._url_dirty = True
        alias = str(data.get("credential_alias", ""))
        if alias:
            idx = self.cred_combo.findData(alias)
            if idx >= 0:
                self.cred_combo.setCurrentIndex(idx)
        self.url_input.setText(str(data.get("url", "")))
        self.user_input.setText(str(data.get("username", "")))
        self.pass_input.setText(str(data.get("password", "")))
        self.expected_input.setText(str(data.get("expected", "")))
        self.objective_input.setPlainText(str(data.get("objective", "")))

    def _load_local_hms_demo(self) -> None:
        if self._demo_server is None:
            try:
                server = HMSDemoServer()
                server.start()
                self._demo_server = server
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Demo Server Error", f"Could not start the local HMS demo: {exc}")
                return
        self._url_dirty = True
        self.url_input.setText(f"{self._demo_server.base_url}/login")
        self.user_input.setText("demo")
        self.pass_input.setText("demo123")
        self.expected_input.setText("Welcome to HMS Dashboard")
        self.objective_input.setPlainText(
            "Log in with {{TEST_USERNAME}} and {{TEST_PASSWORD}} and verify Welcome to HMS Dashboard is visible."
        )

    def _discover_app(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Enter an Application URL first.")
            return
        if not self._ensure_host_allowed(url):
            return
        from core.agent.discovery import AppDiscovery

        disc_settings, _, _ = self._scoped_settings(url)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            amap = AppDiscovery(disc_settings).discover(url, max_pages=3)
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Discovery Error", (str(exc).splitlines() or ["Discovery failed."])[0])
            return
        QApplication.restoreOverrideCursor()
        summary = "\n".join(f"- {p.title or p.url} ({len(p.inputs)} inputs, {len(p.buttons)} buttons)" for p in amap.pages)
        QMessageBox.information(self, "Application Discovery", f"Discovered {len(amap.pages)} page(s):\n{summary}")

    def _run_exploratory(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Enter an Application URL first.")
            return
        if not self._ensure_host_allowed(url):
            return
        if self._running:
            return
        from core.agent.menu_crawler import AuthenticatedMenuExplorer

        run_settings, project_name, env_name = self._scoped_settings(url)

        username = self.user_input.text()
        password = self.pass_input.text()
        alias = self.cred_combo.currentData() or ""
        if alias and self.cred_mgr is not None:
            try:
                sec = self.cred_mgr.get_secrets_for_alias(alias)
                username = sec.get("TEST_USERNAME", username)
                password = sec.get("TEST_PASSWORD", password)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Credential error", f"Could not read '{alias}' from keyring: {exc}")

        session_name = self.session_input.text().strip() or None
        self._stop_event.clear()
        self._pause_event.clear()
        self._last_report = None
        self.bug_card.setVisible(False)
        self.timeline_list.clear()
        self.logs_box.clear()
        self.actions_val.setText("0")
        self.assertions_val.setText("0/0")
        self.duration_val.setText("0s")
        deep = self.deep_chk.isChecked()
        interact = self.interact_chk.isChecked()
        submit_forms = deep and self.submit_chk.isChecked()
        if submit_forms and run_settings.execution.read_only:
            QMessageBox.information(
                self,
                "Read-only environment",
                f"'{env_name}' is read-only, so forms will be tested without submitting data to POST forms.",
            )
            submit_forms = False
        self.live_status_lbl.setText("Starting Auto Explore Menus" + (" (deep: forms)..." if deep else "..."))
        self._set_running(True)

        def worker() -> None:
            try:
                report = AuthenticatedMenuExplorer(run_settings).run(
                    url=url,
                    username=username,
                    password=password,
                    project_name=project_name,
                    environment_name=env_name,
                    session_name=session_name,
                    stop_event=self._stop_event,
                    pause_event=self._pause_event,
                    event_callback=self._signals.event.emit,
                    deep=deep,
                    submit_forms=submit_forms,
                    interact=interact,
                )
                if self.db is not None:
                    try:
                        self.db.save_execution_report(
                            report, project_name=project_name, environment_name=env_name, test_case_id=None
                        )
                    except Exception as exc:  # noqa: BLE001
                        self._signals.log.emit(f"Could not save Explore run to history database: {exc}")
            except Exception as exc:  # noqa: BLE001 - never leave the UI stuck in "running"
                reason = SafetyPolicyEngine.mask_secrets(
                    str(exc), {"TEST_USERNAME": username, "TEST_PASSWORD": password}
                )
                report = ExecutionReport(
                    run_id="error",
                    objective=f"Auto Explore all menus & tabs on {url}",
                    url=url,
                    status=ExecutionStatus.ERROR,
                    mode="ai",
                    started_at=datetime.now().isoformat(timespec="seconds"),
                    summary=f"Auto Explore failed: {reason}",
                )
            self._signals.finished.emit(report)

        self._worker_thread = threading.Thread(target=worker, daemon=True)
        self._worker_thread.start()

    def _preview_plan(self) -> None:
        expected = [e.strip() for e in self.expected_input.text().split("|") if e.strip()]
        plan = TestPlanner().build_plan(
            objective=self.objective_input.toPlainText().strip(),
            url=self.url_input.text().strip(),
            expected_results=expected,
        )
        goals_txt = "\n".join(f"- {g.goal_id}: {g.description}" for g in plan.goals)
        QMessageBox.information(
            self,
            "Generated Test Plan",
            f"Objective: {plan.objective}\n\nGoals:\n{goals_txt or 'None'}\n\nCompletion: {plan.completion_criteria}",
        )

    def _ensure_host_allowed(self, url: str) -> bool:
        """Prompt to add an unrecognized URL host to the active environment's allowed_hosts."""
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            return True
        if self._demo_host_for(url):
            return True
        p_idx = self.project_combo.currentIndex()
        e_idx = self.env_combo.currentIndex()
        if not (0 <= p_idx < len(self._projects) and 0 <= e_idx < len(self._projects[p_idx].environments)):
            return True
        env = self._projects[p_idx].environments[e_idx]
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            QMessageBox.warning(self, "Invalid URL", f"'{url}' has an invalid port.")
            return False
        if SafetyPolicyEngine()._host_matches(hostname, env.allowed_hosts, port):
            return True
        ans = QMessageBox.question(
            self,
            "Allow Navigation Host?",
            f"Domain '{hostname}' is not in '{env.name}' Allowed Navigation Hosts.\n\n"
            f"Add '{hostname}' to this environment and continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            env.allowed_hosts = list(dict.fromkeys([*env.allowed_hosts, hostname]))
            self.project_store.save(self._projects)
            return True
        return False

    def _start_testing(self) -> None:
        url = self.url_input.text().strip()
        expected = [e.strip() for e in self.expected_input.text().split("|") if e.strip()]
        if not url:
            QMessageBox.warning(self, "Missing Input", "Enter an Application URL.")
            return
        if not self._ensure_host_allowed(url):
            return
        if self._running:
            return

        run_settings = AppSettings(
            ollama=self.settings.ollama.model_copy(),
            execution=self.settings.execution.model_copy(),
        )
        run_settings.execution.headless = self.headless_chk.isChecked()
        run_settings.execution.require_approval_for_sensitive = self.approval_chk.isChecked()

        p_idx = self.project_combo.currentIndex()
        e_idx = self.env_combo.currentIndex()
        if 0 <= p_idx < len(self._projects) and 0 <= e_idx < len(self._projects[p_idx].environments):
            env = self._projects[p_idx].environments[e_idx]
            hosts = list(env.allowed_hosts)
            # The built-in demo server is always allowed, but only that exact server (host:port).
            if demo_host := self._demo_host_for(url):
                hosts.append(demo_host)
            run_settings.execution.allowed_hosts = list(dict.fromkeys(hosts))
            run_settings.execution.allowed_asset_hosts = list(
                dict.fromkeys([*self.settings.execution.allowed_asset_hosts, *env.allowed_asset_hosts])
            )
            run_settings.execution.allow_destructive = env.allow_destructive and not env.read_only
            run_settings.execution.read_only = env.read_only
            # An environment that requires approval cannot be relaxed by unticking the box.
            run_settings.execution.require_approval_for_sensitive = (
                self.approval_chk.isChecked() or env.require_approval_for_sensitive
            )
            self._active_project = self._projects[p_idx].name
            self._active_env = env.name

        self._stop_event.clear()
        self._pause_event.clear()
        self._last_report = None
        self.bug_card.setVisible(False)
        self.timeline_list.clear()
        self.logs_box.clear()
        self.actions_val.setText("0")
        self.assertions_val.setText(f"0/{len(expected)}")
        self.duration_val.setText("0s")
        self.live_status_lbl.setText("Starting browser...")

        secrets: dict[str, str] = {}
        alias = self.cred_combo.currentData() or ""
        if alias and self.cred_mgr is not None:
            try:
                secrets.update(self.cred_mgr.get_secrets_for_alias(alias))
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Credential error", f"Could not read '{alias}' from keyring: {exc}")
        if not secrets:
            if self.user_input.text():
                secrets["TEST_USERNAME"] = self.user_input.text()
            if self.pass_input.text():
                secrets["TEST_PASSWORD"] = self.pass_input.text()

        objective = self.objective_input.toPlainText().strip()
        session_name = self.session_input.text().strip() or None
        project_name = self._active_project or "Default"
        env_name = self._active_env or "Local"
        selected_mode = str(self.mode_combo.currentData() or "auto")
        save_rec = self.save_rec_chk.isChecked()
        active_tc_id = self._active_test_case_id
        active_rec = self._active_recording
        if active_tc_id is not None and self.db is not None:
            active_rec = RecordingService(self.db).get_active(active_tc_id)
            self._active_recording = active_rec
        ds_obj = self.dataset_combo.currentData()
        ds_rows: list[dict[str, Any] | None] = (
            list(DatasetService(self.db).get_rows(ds_obj, enabled_only=True))
            if (ds_obj is not None and self.db is not None)
            else [None]
        )
        if not ds_rows:
            ds_rows = [None]
        timeout_sec = 120

        def _wait_for(lock: threading.Event, timeout: float | None) -> bool:
            """Wait for the UI thread's answer, but give up if the run is stopped or times out."""
            deadline = None if timeout is None else time.monotonic() + timeout
            while not lock.wait(0.5):
                if self._stop_event.is_set():
                    return False
                if deadline is not None and time.monotonic() > deadline:
                    return False
            return True

        def approval_cb(req: ApprovalRequest) -> ApprovalDecision:
            self._approval_lock.clear()
            self._approval_result = ApprovalDecision.REJECT
            self._signals.approval_needed.emit(req)
            if not _wait_for(self._approval_lock, None):
                return ApprovalDecision.STOP if self._stop_event.is_set() else ApprovalDecision.REJECT
            return self._approval_result

        def intervention_cb(req: InterventionRequest) -> InterventionOutcome:
            self._intervention_lock.clear()
            self._intervention_result = InterventionOutcome.CANCELLED
            self._signals.intervention_needed.emit(req)
            if not _wait_for(self._intervention_lock, float(getattr(req, "timeout_sec", timeout_sec) or timeout_sec)):
                return InterventionOutcome.CANCELLED
            return self._intervention_result

        def worker() -> None:
            try:
                orch = AgentOrchestrator(
                    settings=run_settings,
                    log_callback=lambda m: self._signals.log.emit(m),
                )
                use_replay = (selected_mode == "replay") or (selected_mode == "auto" and active_rec is not None)
                rep = None
                for row_idx, ds_row in enumerate(ds_rows, start=1):
                    if self._stop_event.is_set():
                        break
                    row_expected = (
                        DatasetService.extract_row_expected(ds_row) if ds_row is not None else []
                    ) or expected
                    row_url = DatasetService.render_template(url, ds_row) if ds_row is not None else url
                    row_obj = DatasetService.render_template(objective, ds_row) if ds_row is not None else objective
                    if ds_row is not None:
                        self._signals.log.emit(
                            f"--- Dataset row {row_idx}/{len(ds_rows)}: {DatasetService.mask_sensitive_row(ds_row)} ---"
                        )
                    if selected_mode == "replay" and active_rec is None:
                        rep = ExecutionReport(
                            run_id="norec",
                            objective=row_obj,
                            url=row_url,
                            status=ExecutionStatus.INCOMPLETE,
                            mode="replay",
                            started_at=datetime.now().isoformat(timespec="seconds"),
                            summary="No active recording loaded for Replay only mode.",
                        )
                    elif use_replay and active_rec is not None:
                        # Strict Replay Only: never invoke AI fallback when selected_mode == "replay".
                        fallback = orch if (selected_mode == "auto" and run_settings.execution.allow_ai_fallback) else None
                        rep = ReplayEngine(
                            settings=run_settings,
                            log_callback=lambda m: self._signals.log.emit(m),
                        ).run(
                            recording=active_rec,
                            url=row_url,
                            secrets=secrets,
                            dataset_row=ds_row,
                            expected_results=row_expected,
                            objective=row_obj,
                            stop_event=self._stop_event,
                            pause_event=self._pause_event,
                            approval_callback=approval_cb,
                            intervention_callback=intervention_cb,
                            event_callback=lambda ev: self._signals.event.emit(ev),
                            fallback_orchestrator=fallback,
                            prefer_expected_results=True,
                        )
                        # A user-cancelled run says nothing about the recording's health.
                        if (
                            self.db is not None
                            and active_rec.id is not None
                            and rep.status != ExecutionStatus.CANCELLED
                        ):
                            rec_svc = RecordingService(self.db)
                            rec_svc.record_result(
                                active_rec.id,
                                passed=(rep.status == ExecutionStatus.PASS),
                                status=rep.status.value,
                                needs_update=True if rep.healed_steps else None,
                            )
                            if rep.mode == "hybrid" and rep.status == ExecutionStatus.PASS and rep.recording is not None and save_rec and active_tc_id is not None:
                                saved = rec_svc.save(active_tc_id, rep.recording, make_active=True)
                                self._active_recording = saved
                    else:
                        rep = orch.run(
                            url=row_url,
                            objective=row_obj,
                            expected_results=row_expected,
                            secrets=secrets,
                            dataset_row=ds_row,
                            stop_event=self._stop_event,
                            pause_event=self._pause_event,
                            approval_callback=approval_cb,
                            intervention_callback=intervention_cb,
                            session_name=session_name,
                            event_callback=lambda ev: self._signals.event.emit(ev),
                            test_case_id=active_tc_id,
                        )
                        if rep.status == ExecutionStatus.PASS and rep.recording is not None and save_rec and self.db is not None:
                            tc_id = active_tc_id
                            if tc_id is None:
                                tc = TestCaseService(self.db).create(
                                    name=objective[:60] or "Recorded Run",
                                    instruction=objective,
                                    expected_results="|".join(expected),
                                    url=url,
                                    project_name=project_name,
                                )
                                tc_id = tc.id
                                self._active_test_case_id = tc_id
                            saved = RecordingService(self.db).save(tc_id, rep.recording, make_active=True)
                            rep.recording = saved
                            rep.recording_id = saved.id
                            self._active_recording = saved
                    if self.db is not None and rep is not None:
                        try:
                            self.db.save_execution_report(
                                rep, project_name=project_name, environment_name=env_name, test_case_id=active_tc_id
                            )
                        except Exception as exc:  # noqa: BLE001
                            self._signals.log.emit(f"Could not save run to history database: {exc}")
            except Exception as exc:  # noqa: BLE001 - never leave the UI stuck in "running"
                rep = ExecutionReport(
                    run_id="error",
                    objective=objective,
                    url=url,
                    status=ExecutionStatus.ERROR,
                    started_at=datetime.now().isoformat(timespec="seconds"),
                    summary=f"Unexpected error before/while running: {exc}",
                )
            if rep is not None:
                self._signals.finished.emit(rep)

        # Disable controls only now: any exception above (DB, keyring) must not leave the UI locked.
        self._set_running(True)
        self._worker_thread = threading.Thread(target=worker, daemon=True)
        self._worker_thread.start()

    def _toggle_pause(self) -> None:
        if self._pause_event.is_set():
            self._pause_event.clear()
            self.pause_btn.setText("Pause")
            self.live_status_lbl.setText("Resuming...")
        else:
            self._pause_event.set()
            self.pause_btn.setText("Resume")
            self.live_status_lbl.setText("Paused")

    def _stop_testing(self) -> None:
        self._stop_event.set()
        self._pause_event.clear()
        self.live_status_lbl.setText("Stopping...")

    def _on_log(self, msg: str) -> None:
        self.logs_box.append(msg)

    def _on_event(self, ev: dict[str, Any]) -> None:
        etype = ev.get("type")
        if etype == "timeline":
            self.timeline_list.addItem(QListWidgetItem(f"✓  {ev.get('text', '')}"))
        elif etype == "status":
            self.live_status_lbl.setText(str(ev.get("text", "")))
        elif etype == "step":
            ok = bool(ev.get("ok", True))
            item = QListWidgetItem(f"{'✓' if ok else '✗'}  {ev.get('step_number')}. {ev.get('label', '')}")
            if not ok:
                item.setForeground(QBrush(QColor("#ef4444")))
            self.timeline_list.addItem(item)
            self.timeline_list.scrollToBottom()
            self.actions_val.setText(str(ev.get("actions", 0)))
            self.assertions_val.setText(f"{ev.get('passed_goals', 0)}/{ev.get('total_goals', 0)}")
            self.duration_val.setText(f"{ev.get('duration', 0)}s")
            if shot := ev.get("screenshot"):
                self._update_screenshot(shot)

    def _update_screenshot(self, path: str) -> None:
        if Path(path).exists():
            pix = QPixmap(path)
            if not pix.isNull():
                self.screenshot_lbl.setPixmap(
                    pix.scaled(
                        self.screenshot_lbl.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )

    def _on_approval_prompt(self, req: ApprovalRequest) -> None:
        dlg = ApprovalDialog(req, self)
        dlg.exec()
        self._approval_result = dlg.decision
        self._approval_lock.set()

    def _on_intervention_prompt(self, req: InterventionRequest) -> None:
        dlg = InterventionDialog(req, self)
        dlg.exec()
        self._intervention_result = dlg.outcome
        self._intervention_lock.set()

    def _refresh_saved_recordings(self, select_tc_id: int | None = None) -> None:
        self.saved_rec_combo.blockSignals(True)
        try:
            self.saved_rec_combo.clear()
            self.saved_rec_combo.addItem("(none — new)", None)
            if self.db is not None:
                rec_svc = RecordingService(self.db)
                for tc in TestCaseService(self.db).list_all():
                    rec = rec_svc.get_active(tc.id)
                    if rec is not None:
                        self.saved_rec_combo.addItem(
                            f"{tc.name} (v{rec.version}, {len(rec.steps)} steps)",
                            tc.id,
                        )
            target_id = select_tc_id if select_tc_id is not None else self._active_test_case_id
            if target_id is not None:
                idx = self.saved_rec_combo.findData(target_id)
                if idx >= 0:
                    self.saved_rec_combo.setCurrentIndex(idx)
        finally:
            self.saved_rec_combo.blockSignals(False)

    def _on_saved_recording_selected(self, index: int) -> None:
        tc_id = self.saved_rec_combo.itemData(index)
        if tc_id is None:
            self._active_test_case_id = None
            self._active_recording = None
            self._refresh_rec_badge()
            return
        if self.db is None:
            return
        tc = TestCaseService(self.db).get(int(tc_id))
        if tc is not None:
            self.load_test_case(tc.id, tc.url, tc.instruction, tc.expected_results)

    def _delete_selected_recording(self) -> None:
        if self.db is None:
            return
        tc_id = self.saved_rec_combo.currentData()
        if tc_id is None:
            self._manage_saved_recordings()
            return
        label = self.saved_rec_combo.currentText()
        ans = QMessageBox.question(
            self,
            "Delete Recording?",
            f"Delete '{label}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        TestCaseService(self.db).delete(int(tc_id))
        if self._active_test_case_id == int(tc_id):
            self._active_test_case_id = None
            self._active_recording = None
        self._refresh_saved_recordings(select_tc_id=None)
        self._refresh_rec_badge()

    def _manage_saved_recordings(self) -> None:
        if self.db is None:
            return
        rec_svc = RecordingService(self.db)
        tc_svc = TestCaseService(self.db)
        items: list[tuple[int, str]] = []
        for tc in tc_svc.list_all():
            rec = rec_svc.get_active(tc.id)
            if rec is not None:
                items.append((tc.id, f"{tc.name} (v{rec.version}, {len(rec.steps)} steps)"))
        if not items:
            QMessageBox.information(self, "Saved Recordings", "No saved recordings found.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Saved Recordings — Select & Delete")
        dlg.resize(440, 340)
        lay = QVBoxLayout(dlg)

        select_all_chk = QCheckBox("Select All")
        lay.addWidget(select_all_chk)

        list_w = QListWidget()
        for tc_id, label in items:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, tc_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            list_w.addItem(item)
        lay.addWidget(list_w, stretch=1)

        def _toggle_all(checked: bool) -> None:
            state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            for i in range(list_w.count()):
                list_w.item(i).setCheckState(state)

        select_all_chk.toggled.connect(_toggle_all)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("DangerButton")
        close_btn = QPushButton("Close")
        close_btn.setObjectName("SecondaryButton")
        btn_row.addWidget(del_btn)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        def _delete_checked() -> None:
            ids = [
                int(list_w.item(i).data(Qt.ItemDataRole.UserRole))
                for i in range(list_w.count())
                if list_w.item(i).checkState() == Qt.CheckState.Checked
            ]
            if not ids:
                QMessageBox.information(dlg, "No Selection", "Select at least one recording to delete.")
                return
            ans = QMessageBox.question(
                dlg,
                "Delete Recordings?",
                f"Delete {len(ids)} selected recording(s)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            for tc_id in ids:
                tc_svc.delete(tc_id)
                if self._active_test_case_id == tc_id:
                    self._active_test_case_id = None
                    self._active_recording = None
            self._refresh_saved_recordings(select_tc_id=self._active_test_case_id)
            self._refresh_rec_badge()
            dlg.accept()

        del_btn.clicked.connect(_delete_checked)
        close_btn.clicked.connect(dlg.reject)
        dlg.exec()

    def load_test_case(self, test_case_id: int | None, url: str, instruction: str, expected: str) -> None:
        self._active_test_case_id = test_case_id
        self._active_recording = (
            RecordingService(self.db).get_active(test_case_id)
            if (test_case_id is not None and self.db is not None)
            else None
        )
        if url:
            self._url_dirty = True
            self.url_input.setText(url)
        self.objective_input.setPlainText(instruction)
        self.expected_input.setText(expected)
        self._refresh_rec_badge()
        self._refresh_saved_recordings(select_tc_id=test_case_id)

    def _refresh_rec_badge(self) -> None:
        if hasattr(self, "start_btn"):
            use_rec = self._active_recording is not None and self.mode_combo.currentData() != "ai"
            self.start_btn.setText(" Run Selected Recording" if use_rec else " Start AI Testing")
        if self._active_recording is None:
            self.rec_badge.setText("Recording: none")
            return
        st = self._active_recording.stats.last_replay_status or "new"
        upd = " (needs update)" if self._active_recording.needs_update else ""
        self.rec_badge.setText(f"Recording v{self._active_recording.version} - last replay {st}{upd}")

    def _start_manual_record(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Enter an Application URL first.")
            return
        if not self._ensure_host_allowed(url):
            return
        if self._running:
            QMessageBox.information(self, "Run in progress", "Stop the current run before recording.")
            return
        run_settings = AppSettings(
            ollama=self.settings.ollama.model_copy(),
            execution=self.settings.execution.model_copy(),
        )
        run_settings.execution.headless = False
        p_idx = self.project_combo.currentIndex()
        e_idx = self.env_combo.currentIndex()
        if 0 <= p_idx < len(self._projects) and 0 <= e_idx < len(self._projects[p_idx].environments):
            env = self._projects[p_idx].environments[e_idx]
            hosts = list(env.allowed_hosts)
            if demo_host := self._demo_host_for(url):
                hosts.append(demo_host)
            run_settings.execution.allowed_hosts = list(dict.fromkeys(hosts))
            run_settings.execution.allowed_asset_hosts = list(
                dict.fromkeys([*self.settings.execution.allowed_asset_hosts, *env.allowed_asset_hosts])
            )
            run_settings.execution.read_only = env.read_only

        expected = [e.strip() for e in self.expected_input.text().split("|") if e.strip()]
        done_evt = threading.Event()
        rec_signals = _RecSignals()
        rec_holder: dict[str, Any] = {"rec": None, "error": ""}

        recorder = ManualRecorder(
            settings=run_settings,
            on_step=lambda count: rec_signals.step_count.emit(count),
            secrets=self._current_password_secrets(),
        )

        def rec_worker() -> None:
            try:
                recorder.start(url)
                while not done_evt.is_set():
                    try:
                        recorder.poll(80)
                    except Exception:  # noqa: BLE001
                        break
                rec_holder["rec"] = recorder.stop(
                    expected_results=expected,
                    test_case_id=self._active_test_case_id,
                )
            except Exception as exc:  # noqa: BLE001
                rec_holder["error"] = str(exc)
                rec_signals.error.emit(str(exc))

        rec_thread = threading.Thread(target=rec_worker, daemon=True)

        dlg = QDialog(None)
        dlg.setWindowTitle("Manual Recorder Toolbar")
        dlg.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.CustomizeWindowHint
        )
        lay = QVBoxLayout(dlg)
        cnt_lbl = QLabel("Recorded steps: 0 | Assertions: 0")
        lay.addWidget(cnt_lbl)
        manual_assertions: list[AssertionSpec] = []
        cancelled = {"flag": False}

        row1 = QHBoxLayout()
        pause_b = QPushButton("Pause")
        pause_b.setObjectName("SecondaryButton")
        undo_b = QPushButton("Undo Step")
        undo_b.setObjectName("SecondaryButton")
        assert_b = QPushButton("Add Assertion")
        assert_b.setObjectName("OutlinePurpleButton")
        row1.addWidget(pause_b)
        row1.addWidget(undo_b)
        row1.addWidget(assert_b)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        cancel_b = QPushButton("Cancel")
        cancel_b.setObjectName("DangerButton")
        stop_b = QPushButton("Stop && Review")
        stop_b.setObjectName("PrimaryButton")
        row2.addWidget(cancel_b)
        row2.addWidget(stop_b)
        lay.addLayout(row2)

        def _update_lbl(count: int | None = None) -> None:
            sc = recorder.step_count if count is None else count
            cnt_lbl.setText(f"Recorded steps: {sc} | Assertions: {len(manual_assertions)}")

        def _on_rec_err(msg: str) -> None:
            cancelled["flag"] = True
            dlg.reject()
            QMessageBox.warning(self, "Recorder Error", msg)

        rec_signals.step_count.connect(_update_lbl)
        rec_signals.error.connect(_on_rec_err)

        def toggle_p() -> None:
            if recorder.paused:
                recorder.resume()
                pause_b.setText("Pause")
            else:
                recorder.pause()
                pause_b.setText("Resume")

        def undo_s() -> None:
            recorder.undo_last_step()
            _update_lbl()

        def add_assert() -> None:
            from ui.screens.test_management import AssertionEditDialog

            steps_now = list(recorder.builder._steps) if recorder.builder is not None else []
            adlg = AssertionEditDialog(steps_now, default_id=f"A{len(manual_assertions) + 1}", parent=dlg)
            if adlg.exec():
                manual_assertions.append(adlg.to_spec())
                _update_lbl()

        def on_cancel() -> None:
            cancelled["flag"] = True
            dlg.reject()

        pause_b.clicked.connect(toggle_p)
        undo_b.clicked.connect(undo_s)
        assert_b.clicked.connect(add_assert)
        cancel_b.clicked.connect(on_cancel)
        stop_b.clicked.connect(dlg.accept)

        dlg.adjustSize()
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            dlg.move(geo.right() - dlg.width() - 24, geo.top() + 24)
        rec_thread.start()
        dlg.show()
        dlg.raise_()
        dlg.exec()
        done_evt.set()
        rec_thread.join(timeout=25)

        rec = rec_holder["rec"]
        if cancelled["flag"]:
            return
        if rec is None:
            if rec_holder["error"]:
                QMessageBox.warning(self, "Recorder Error", rec_holder["error"])
            return
        if manual_assertions:
            rec.assertions.extend(manual_assertions)
        if self.db is not None:
            from ui.screens.test_management import ViewStepsDialog

            rec_svc = RecordingService(self.db)
            review = ViewStepsDialog(rec, rec_svc, self)
            review.setWindowTitle("Review Recorded Steps & Assertions Before Saving")
            if not review.exec():
                return
            rec = review.rec
            tc_svc = TestCaseService(self.db)
            existing_tc = tc_svc.get(self._active_test_case_id) if self._active_test_case_id is not None else None
            default_name = existing_tc.name if existing_tc is not None else f"Manual {url[:40]}"
            rec_name, ok = QInputDialog.getText(
                self,
                "Save Recording",
                "Enter a name for this recording:",
                text=default_name,
            )
            if not ok:
                return
            rec_name = rec_name.strip() or default_name
            if existing_tc is not None and rec_name == existing_tc.name:
                tc_id = existing_tc.id
            else:
                tc = tc_svc.create(
                    name=rec_name,
                    instruction=self.objective_input.toPlainText().strip() or f"Manual recording on {url}",
                    expected_results="|".join(expected),
                    url=url,
                    project_name=self.project_combo.currentText() or "Hospital Management",
                )
                tc_id = tc.id
                self._active_test_case_id = tc_id
            saved = rec_svc.save(tc_id, rec, make_active=True)
            self._active_recording = saved
            self._refresh_rec_badge()
            self._refresh_saved_recordings(select_tc_id=tc_id)
        if recorder.blocked_navigations:
            QMessageBox.information(
                self,
                "Blocked Navigations",
                "Some unauthorized navigations were blocked:\n" + "\n".join(recorder.blocked_navigations),
            )

    def _on_finished(self, report: ExecutionReport) -> None:
        self._set_running(False)
        self._pause_event.clear()
        self.log_bug_btn.setEnabled(True)
        self.actions_val.setText(str(report.total_actions))
        passed_g = sum(1 for g in report.goals if g.status.value == "Completed")
        self.assertions_val.setText(f"{passed_g}/{len(report.goals)}")
        self.duration_val.setText(f"{report.duration_seconds}s")
        self.live_status_lbl.setText(f"[{report.mode.upper()}] {report.status.value}: {report.summary}")
        self._last_report = report
        if report.status not in (ExecutionStatus.PASS, ExecutionStatus.CANCELLED):
            self.bug_summary_lbl.setText(self._format_bug_summary(report))
            self.bug_card.setVisible(True)
        else:
            self.bug_card.setVisible(False)
        self._refresh_rec_badge()
        self._refresh_saved_recordings(select_tc_id=self._active_test_case_id)
        if report.screenshots:
            self._update_screenshot(report.screenshots[-1])
        if self.on_run_finished:
            self.on_run_finished()

    @staticmethod
    def _format_bug_summary(report: ExecutionReport) -> str:
        lines = [f"Status: {report.status.value}  |  URL: {report.url}"]
        if report.summary:
            lines.append(f"Reason: {report.summary}")
        failed_steps = [s for s in report.steps if s.status != "OK"]
        if failed_steps:
            last_err = failed_steps[-1]
            lines.append(f"Failed Step {last_err.step_number} ({last_err.tool_name}): {last_err.result_summary}")
        failed_asserts = [a for a in report.assertions if not a.passed]
        if failed_asserts:
            a = failed_asserts[0]
            lines.append(f"Expected: {a.expected_value}  |  Actual: {a.actual_value[:140]}")
        if report.console_errors:
            lines.append(f"Console Errors ({len(report.console_errors)}): {report.console_errors[0][:140]}")
        if report.failed_requests:
            lines.append(f"Failed HTTP Requests ({len(report.failed_requests)}): {report.failed_requests[0][:140]}")
        return "\n".join(lines)

    @staticmethod
    def _build_bug_markdown(report: ExecutionReport) -> str:
        steps_md = "\n".join(
            f"{s.step_number}. [{s.status}] `{s.tool_name}` — {s.result_summary}" for s in report.steps
        ) or "_No steps recorded_"
        failed_asserts = "\n".join(
            f"- Expected `{a.expected_value}`, Actual `{a.actual_value[:200]}`"
            for a in report.assertions
            if not a.passed
        ) or f"- {report.summary}"
        console_md = "\n".join(f"- {e}" for e in report.console_errors[:10]) or "_None_"
        net_md = "\n".join(f"- {r}" for r in report.failed_requests[:10]) or "_None_"
        return (
            f"### [{report.status.value}] {report.objective or report.url}\n"
            f"- **URL**: {report.url}\n"
            f"- **Project / Env**: {report.project_name or 'Default'} / {report.environment_name or 'Local'}\n"
            f"- **Run ID**: `{report.run_id}`\n\n"
            f"#### Summary\n{report.summary}\n\n"
            f"#### Steps Executed\n{steps_md}\n\n"
            f"#### Expected vs Actual\n{failed_asserts}\n\n"
            f"#### Console Errors\n{console_md}\n\n"
            f"#### Failed HTTP Requests\n{net_md}\n\n"
            f"#### Evidence\n"
            f"- Screenshot: `{report.screenshots[-1] if report.screenshots else 'none'}`\n"
            f"- Trace: `{report.trace_path or 'none'}`\n"
        )

    def _log_bug_from_last_run(self) -> None:
        if self._last_report is None:
            return
        if self.db is None:
            QMessageBox.warning(self, "Database Unavailable", "Cannot save defect without an active database.")
            return
        default_title = f"[{self._last_report.status.value}] {(self._last_report.summary or self._last_report.url)[:70]}"
        title, ok = QInputDialog.getText(self, "Log Bug", "Defect title:", text=default_title)
        if not ok:
            return
        row = DefectService(self.db).create_from_report(self._last_report, title=title.strip() or default_title)
        self.log_bug_btn.setEnabled(False)  # one defect per run; re-enabled by the next run
        QMessageBox.information(
            self,
            "Bug Logged",
            f"Saved defect {row.defect_code}: {row.title}\n\nView it anytime under History -> Defects & Retest.",
        )

    def _copy_bug_report(self) -> None:
        if self._last_report is None:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._build_bug_markdown(self._last_report))
        QMessageBox.information(self, "Copied", "Bug report copied to clipboard (Markdown).")

    def cleanup(self) -> None:
        self._stop_event.set()
        self._pause_event.clear()
        self._approval_lock.set()
        self._intervention_lock.set()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=15)  # lets Chromium shut down cleanly
        if self._demo_server is not None:
            self._demo_server.stop()
            self._demo_server = None
