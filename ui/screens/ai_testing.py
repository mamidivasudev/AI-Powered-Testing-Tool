"""AI Testing Assistant screen matching the user's dark-theme mockup (Sections 11, 34)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from config.settings import AppSettings
from core.agent.orchestrator import AgentOrchestrator
from core.approvals.intervention import InterventionOutcome, InterventionRequest
from core.models import ApprovalDecision, ApprovalRequest, ExecutionReport
from core.planner.planner import TestPlanner
from demo_application.server import HMSDemoServer
from services.projects.store import ProjectProfile, ProjectStore
from ui.components.widgets import ApprovalDialog, InterventionDialog, make_card


class _RunSignals(QObject):
    log = Signal(str)
    event = Signal(dict)
    finished = Signal(object)
    approval_needed = Signal(object)
    intervention_needed = Signal(object)


class AITestingScreen(QWidget):
    """Primary autonomous testing workspace."""

    def __init__(
        self,
        settings: AppSettings,
        project_store: ProjectStore,
        on_run_finished: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.project_store = project_store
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

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 12, 20, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("AI Testing Assistant")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        demo_btn = QPushButton("Load Local HMS Demo")
        demo_btn.setObjectName("SecondaryButton")
        demo_btn.clicked.connect(self._load_local_hms_demo)
        header.addWidget(demo_btn)
        root.addLayout(header)

        # Row 1: Project + Environment cards (matches mockup)
        pe_row = QHBoxLayout()
        proj_card, proj_lay = make_card("Project")
        self.project_combo = QComboBox()
        self.project_combo.currentIndexChanged.connect(self._on_project_changed)
        proj_lay.addWidget(self.project_combo)
        pe_row.addWidget(proj_card)

        env_card, env_lay = make_card("Environment")
        self.env_combo = QComboBox()
        self.env_combo.currentIndexChanged.connect(self._on_env_changed)
        env_lay.addWidget(self.env_combo)
        pe_row.addWidget(env_card)
        root.addLayout(pe_row)

        # Row 2: Application URL card
        url_card, url_lay = make_card("Application URL")
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("http://127.0.0.1:8000/login")
        url_lay.addWidget(self.url_input)
        root.addWidget(url_card)

        # Row 3: What do you want to test? + Expected + Credentials/Options
        prompt_card, prompt_lay = make_card("What do you want to test?")
        self.objective_input = QTextEdit()
        self.objective_input.setMaximumHeight(50)
        self.objective_input.setPlainText(
            "Log in with {{TEST_USERNAME}} and {{TEST_PASSWORD}} and verify Welcome to HMS Dashboard is visible."
        )
        prompt_lay.addWidget(self.objective_input)

        opts_row = QHBoxLayout()
        self.expected_input = QLineEdit("Welcome to HMS Dashboard")
        self.expected_input.setPlaceholderText("Expected result(s), | separated")
        self.user_input = QLineEdit("demo")
        self.user_input.setPlaceholderText("TEST_USERNAME")
        self.pass_input = QLineEdit("demo123")
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_input.setPlaceholderText("TEST_PASSWORD")
        self.headless_chk = QCheckBox("Headless")
        self.approval_chk = QCheckBox("Approve Sensitive")
        opts_row.addWidget(QLabel("Expected:"))
        opts_row.addWidget(self.expected_input, stretch=2)
        opts_row.addWidget(QLabel("User:"))
        opts_row.addWidget(self.user_input, stretch=1)
        opts_row.addWidget(QLabel("Pass:"))
        opts_row.addWidget(self.pass_input, stretch=1)
        opts_row.addWidget(self.headless_chk)
        opts_row.addWidget(self.approval_chk)
        prompt_lay.addLayout(opts_row)
        root.addWidget(prompt_card)

        # Row 4: Action buttons (Start AI Testing + Generate Plan + Pause + Stop)
        btn_row = QHBoxLayout()
        self.start_btn = QPushButton("Start AI Testing")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self._start_testing)

        self.plan_btn = QPushButton("Generate Plan")
        self.plan_btn.setObjectName("SecondaryButton")
        self.plan_btn.clicked.connect(self._preview_plan)

        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setObjectName("SecondaryButton")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._toggle_pause)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_testing)

        btn_row.addWidget(self.start_btn, stretch=4)
        btn_row.addWidget(self.plan_btn, stretch=1)
        btn_row.addWidget(self.pause_btn, stretch=1)
        btn_row.addWidget(self.stop_btn, stretch=1)
        root.addLayout(btn_row)

        # Row 5: LIVE EXECUTION timeline + Live Screenshot Viewer
        split = QSplitter(Qt.Orientation.Horizontal)
        exec_card, exec_lay = make_card("LIVE EXECUTION")
        self.timeline_list = QListWidget()
        exec_lay.addWidget(self.timeline_list)
        self.live_status_lbl = QLabel("Ready")
        exec_lay.addWidget(self.live_status_lbl)
        split.addWidget(exec_card)

        shot_card, shot_lay = make_card("LIVE SCREENSHOT & LOGS")
        self.screenshot_lbl = QLabel("No screenshot yet")
        self.screenshot_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screenshot_lbl.setMinimumHeight(120)
        shot_lay.addWidget(self.screenshot_lbl, stretch=2)
        self.logs_box = QTextEdit()
        self.logs_box.setReadOnly(True)
        self.logs_box.setMaximumHeight(75)
        shot_lay.addWidget(self.logs_box, stretch=1)
        split.addWidget(shot_card)
        split.setSizes([520, 420])
        root.addWidget(split, stretch=1)

        # Row 6: Bottom metric cards (Actions, Assertions, Duration)
        kpi_row = QHBoxLayout()
        a_card, a_lay = make_card("Actions")
        self.actions_val = QLabel("0")
        self.actions_val.setObjectName("MetricValue")
        a_lay.addWidget(self.actions_val)
        kpi_row.addWidget(a_card)

        as_card, as_lay = make_card("Assertions")
        self.assertions_val = QLabel("0/0")
        self.assertions_val.setObjectName("MetricValue")
        as_lay.addWidget(self.assertions_val)
        kpi_row.addWidget(as_card)

        d_card, d_lay = make_card("Duration")
        self.duration_val = QLabel("0s")
        self.duration_val.setObjectName("MetricValue")
        d_lay.addWidget(self.duration_val)
        kpi_row.addWidget(d_card)
        root.addLayout(kpi_row)

        self.reload_projects()

    def reload_projects(self) -> None:
        self._projects = self.project_store.load()
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        for proj in self._projects:
            self.project_combo.addItem(proj.name)
        self.project_combo.blockSignals(False)
        self._on_project_changed(0)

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
            if not self.url_input.text().strip():
                self.url_input.setText(env.base_url)
            self.approval_chk.setChecked(env.require_approval_for_sensitive)

    def _load_local_hms_demo(self) -> None:
        if self._demo_server is None:
            self._demo_server = HMSDemoServer()
            self._demo_server.start()
        self.url_input.setText(f"{self._demo_server.base_url}/login")
        self.user_input.setText("demo")
        self.pass_input.setText("demo123")
        self.expected_input.setText("Welcome to HMS Dashboard")
        self.objective_input.setPlainText(
            "Log in with {{TEST_USERNAME}} and {{TEST_PASSWORD}} and verify Welcome to HMS Dashboard is visible."
        )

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

    def _start_testing(self) -> None:
        url = self.url_input.text().strip()
        expected = [e.strip() for e in self.expected_input.text().split("|") if e.strip()]
        if not url or not expected:
            QMessageBox.warning(self, "Missing Input", "Enter both Application URL and Expected Result(s).")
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
            run_settings.execution.allowed_hosts = list(dict.fromkeys(env.allowed_hosts + ["localhost", "127.0.0.1"]))
            run_settings.execution.allowed_asset_hosts = list(env.allowed_asset_hosts)
            run_settings.execution.allow_destructive = env.allow_destructive and not env.read_only

        self._stop_event.clear()
        self._pause_event.clear()
        self.timeline_list.clear()
        self.logs_box.clear()
        self.actions_val.setText("0")
        self.assertions_val.setText(f"0/{len(expected)}")
        self.duration_val.setText("0s")
        self.live_status_lbl.setText("Starting browser...")
        self.start_btn.setEnabled(False)
        self.pause_btn.setEnabled(True)
        self.pause_btn.setText("Pause")
        self.stop_btn.setEnabled(True)

        secrets = {}
        if self.user_input.text():
            secrets["TEST_USERNAME"] = self.user_input.text()
        if self.pass_input.text():
            secrets["TEST_PASSWORD"] = self.pass_input.text()

        objective = self.objective_input.toPlainText().strip()

        def approval_cb(req: ApprovalRequest) -> ApprovalDecision:
            self._approval_lock.clear()
            self._signals.approval_needed.emit(req)
            self._approval_lock.wait()
            return self._approval_result

        def intervention_cb(req: InterventionRequest) -> InterventionOutcome:
            self._intervention_lock.clear()
            self._signals.intervention_needed.emit(req)
            self._intervention_lock.wait()
            return self._intervention_result

        def worker() -> None:
            orch = AgentOrchestrator(
                settings=run_settings,
                log_callback=lambda m: self._signals.log.emit(m),
            )
            rep = orch.run(
                url=url,
                objective=objective,
                expected_results=expected,
                secrets=secrets,
                stop_event=self._stop_event,
                pause_event=self._pause_event,
                approval_callback=approval_cb,
                intervention_callback=intervention_cb,
                event_callback=lambda ev: self._signals.event.emit(ev),
            )
            self._signals.finished.emit(rep)

        threading.Thread(target=worker, daemon=True).start()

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
            self.timeline_list.addItem(QListWidgetItem(f"✓  {ev.get('step_number')}. {ev.get('label', '')}"))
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

    def _on_finished(self, report: ExecutionReport) -> None:
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.actions_val.setText(str(report.total_actions))
        passed_g = sum(1 for g in report.goals if g.status.value == "Completed")
        self.assertions_val.setText(f"{passed_g}/{len(report.goals)}")
        self.duration_val.setText(f"{report.duration_seconds}s")
        self.live_status_lbl.setText(f"{report.status.value}: {report.summary}")
        if report.screenshots:
            self._update_screenshot(report.screenshots[-1])
        if self.on_run_finished:
            self.on_run_finished()

    def cleanup(self) -> None:
        self._stop_event.set()
        if self._demo_server is not None:
            self._demo_server.stop()
            self._demo_server = None
