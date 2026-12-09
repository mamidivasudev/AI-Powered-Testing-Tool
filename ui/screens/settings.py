"""Application and Ollama Settings screen matching the reference Settings UI."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ai.ollama.client import OllamaClient, OllamaError
from config.settings import AppSettings
from database.repositories.db import DatabaseManager
from services.backup.reset import MIN_PIN_LENGTH, MasterResetService, RESET_CATEGORIES
from services.backup.service import BackupService
from ui.components.widgets import (
    make_card,
    make_icon_input,
    make_page_header,
    make_status_pill,
)
from ui.themes.icons import svg_icon, svg_pixmap


def prompt_new_pin(parent: QWidget, svc: MasterResetService, current_pin: str | None = None) -> str | None:
    """Ask for a new PIN twice and store it. Returns the PIN, or None if cancelled/failed."""
    while True:
        pin, ok = QInputDialog.getText(
            parent, "Set Master Reset PIN", f"Choose a PIN ({MIN_PIN_LENGTH}+ characters):", QLineEdit.EchoMode.Password
        )
        if not ok:
            return None
        if len(pin.strip()) < MIN_PIN_LENGTH:
            QMessageBox.warning(parent, "PIN Too Short", f"The PIN must be at least {MIN_PIN_LENGTH} characters.")
            continue
        confirm, ok = QInputDialog.getText(
            parent, "Confirm PIN", "Re-enter the PIN to confirm:", QLineEdit.EchoMode.Password
        )
        if not ok:
            return None
        if confirm != pin:
            QMessageBox.warning(parent, "PINs Differ", "The two PINs do not match. Try again.")
            continue
        try:
            svc.set_pin(pin, current_pin)
        except ValueError as exc:
            QMessageBox.warning(parent, "PIN Not Saved", str(exc))
            return None
        return pin.strip()


class MasterResetDialog(QDialog):
    """Select data categories to reset (Select All by default) and confirm with optional PIN."""

    def __init__(self, db: DatabaseManager, parent: QWidget | None = None, require_pin: bool = True) -> None:
        super().__init__(parent)
        self.svc = MasterResetService(db)
        self.require_pin = require_pin
        self.setWindowTitle("Master Reset — RecordOnce AI")
        self.setMinimumWidth(480)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        warn = QLabel("<b>Select the data you want to permanently reset:</b>")
        lay.addWidget(warn)

        self.select_all_chk = QCheckBox("Select All")
        self.select_all_chk.setChecked(True)
        lay.addWidget(self.select_all_chk)

        self._cat_checks: dict[str, QCheckBox] = {}
        for key, label in RESET_CATEGORIES:
            chk = QCheckBox(label)
            chk.setChecked(True)
            chk.stateChanged.connect(self._sync_select_all)
            self._cat_checks[key] = chk
            lay.addWidget(chk)

        self.select_all_chk.stateChanged.connect(self._toggle_all)

        self.backup_chk = QCheckBox("Create ZIP backup before resetting")
        self.backup_chk.setChecked(False)
        lay.addSpacing(6)
        lay.addWidget(self.backup_chk)

        btn_row = QHBoxLayout()
        cancel_b = QPushButton("Cancel")
        cancel_b.setObjectName("SecondaryButton")
        cancel_b.clicked.connect(self.reject)
        reset_b = QPushButton("Reset Selected Data")
        reset_b.setObjectName("DangerButton")
        reset_b.clicked.connect(self._confirm_and_reset)
        btn_row.addStretch()
        btn_row.addWidget(cancel_b)
        btn_row.addWidget(reset_b)
        lay.addLayout(btn_row)

    def _toggle_all(self, state: int) -> None:
        checked = state == Qt.CheckState.Checked.value
        for chk in self._cat_checks.values():
            chk.blockSignals(True)
            chk.setChecked(checked)
            chk.blockSignals(False)

    def _sync_select_all(self) -> None:
        all_checked = all(chk.isChecked() for chk in self._cat_checks.values())
        self.select_all_chk.blockSignals(True)
        self.select_all_chk.setChecked(all_checked)
        self.select_all_chk.blockSignals(False)

    def _confirm_and_reset(self) -> None:
        selected = [k for k, chk in self._cat_checks.items() if chk.isChecked()]
        if not selected:
            QMessageBox.warning(self, "Nothing Selected", "Select at least one data category to reset.")
            return

        pin = ""
        if self.require_pin:
            if not self.svc.pin_is_set():
                QMessageBox.information(
                    self, "Set a PIN", "No Master Reset PIN exists yet. Choose one now; it will be required from now on."
                )
                new_pin = prompt_new_pin(self, self.svc)
                if new_pin is None:
                    return
                pin = new_pin
            else:
                pin, ok = QInputDialog.getText(
                    self,
                    "PIN Required",
                    "Enter Master Reset PIN to confirm:",
                    QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return
                if not self.svc.verify_pin(pin):
                    QMessageBox.warning(self, "Invalid PIN", "Incorrect PIN. Master Reset cancelled.")
                    return

        if self.backup_chk.isChecked():
            path, _ = QFileDialog.getSaveFileName(self, "Save Pre-Reset Backup", "recordonce_pre_reset.zip", "ZIP (*.zip)")
            if not path:
                # The user asked for a backup first: never fall through to an unbacked-up reset.
                QMessageBox.information(self, "Reset Cancelled", "No backup location chosen. Nothing was reset.")
                return
            try:
                BackupService().export_backup(Path(path))
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "Backup Failed", f"Could not create the backup, so nothing was reset:\n{exc}")
                return

        try:
            summary = self.svc.reset(selected, pin, require_pin=self.require_pin)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Master Reset Failed", f"The reset could not be completed:\n{exc}")
            return
        details = "\n".join(f"- {k}: {v} item(s) cleared" for k, v in summary.items())
        QMessageBox.information(self, "Master Reset Complete", f"Reset completed:\n{details}")
        self.accept()


class _NoWheelFilter(QObject):
    """Ignore mouse-wheel events on inputs inside a scroll area so scrolling doesn't change values."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)


class SettingsScreen(QWidget):
    """Configure Ollama server, models, execution bounds, and theme."""

    def __init__(
        self,
        settings: AppSettings,
        on_theme_change: Callable[[str], None],
        parent: QWidget | None = None,
        db: DatabaseManager | None = None,
        on_master_reset: Callable[[], None] | None = None,
        nav_labels: list[str] | None = None,
        hidden_nav_tabs: set[str] | None = None,
        on_nav_visibility_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.on_theme_change = on_theme_change
        self.db = db
        self.on_master_reset = on_master_reset
        self.on_nav_visibility_change = on_nav_visibility_change

        outer_lay = QVBoxLayout(self)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        container = QWidget()
        scroll.setWidget(container)
        outer_lay.addWidget(scroll)

        root = QVBoxLayout(container)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        root.addLayout(
            make_page_header(
                "Settings",
                "Configure AI models, execution limits and application preferences",
                "settings",
            )
        )

        card, card_lay = make_card("Ollama & Execution Configuration", icon_name="robot")
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)

        self.url_input = QLineEdit(self.settings.ollama.base_url)
        self.text_model = QComboBox()
        self.text_model.setEditable(True)
        self.text_model.setCurrentText(self.settings.ollama.text_model)

        self.vision_model = QComboBox()
        self.vision_model.setEditable(True)
        self.vision_model.setCurrentText(self.settings.ollama.vision_model)

        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 1.0)
        self.temp_spin.setSingleStep(0.1)
        self.temp_spin.setValue(self.settings.ollama.temperature)

        self.ctx_spin = QSpinBox()
        self.ctx_spin.setRange(1024, 65536)
        self.ctx_spin.setSingleStep(1024)
        self.ctx_spin.setValue(self.settings.ollama.context_limit)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setValue(int(self.settings.ollama.request_timeout_sec))

        self.max_actions_spin = QSpinBox()
        self.max_actions_spin.setRange(1, 100)
        self.max_actions_spin.setValue(self.settings.execution.max_actions)

        self.replay_delay_spin = QDoubleSpinBox()
        self.replay_delay_spin.setRange(0.0, 10.0)
        self.replay_delay_spin.setSingleStep(0.5)
        self.replay_delay_spin.setDecimals(1)
        self.replay_delay_spin.setValue(self.settings.execution.replay_step_delay_sec)
        self.replay_delay_spin.valueChanged.connect(
            lambda v: setattr(self.settings.execution, "replay_step_delay_sec", float(v))
        )

        self.vision_chk = QCheckBox("Enable Vision Analysis (qwen2.5vl:7b)")
        self.vision_chk.setChecked(self.settings.ollama.enable_vision)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light"])
        self.theme_combo.currentTextChanged.connect(self.on_theme_change)

        self.browser_combo = QComboBox()
        self.browser_combo.addItems(["chromium", "firefox", "webkit"])
        self.browser_combo.setCurrentText(self.settings.execution.browser_type)

        self.reset_pin_chk = QCheckBox("Require PIN for Master Reset")
        self.reset_pin_chk.setChecked(self.settings.execution.require_reset_pin)

        refresh_btn = QPushButton(" Refresh Models")
        refresh_btn.setObjectName("OutlinePurpleButton")
        refresh_btn.setIcon(svg_icon("refresh", "#ddd6fe", 14))
        refresh_btn.clicked.connect(self._refresh_models)

        self._no_wheel = _NoWheelFilter(self)
        for w in (
            self.text_model,
            self.vision_model,
            self.temp_spin,
            self.ctx_spin,
            self.timeout_spin,
            self.max_actions_spin,
            self.replay_delay_spin,
            self.theme_combo,
            self.browser_combo,
        ):
            w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            w.installEventFilter(self._no_wheel)

        rows: list[tuple[str, str, QWidget, QWidget | None]] = [
            ("globe", "Ollama Server URL *", make_icon_input(self.url_input, "globe"), None),
            ("file_text", "Text Model *", make_icon_input(self.text_model, "cpu"), refresh_btn),
            ("image", "Vision Model", make_icon_input(self.vision_model, "image"), None),
            ("thermometer", "Temperature", self.temp_spin, None),
            ("test_suites", "Context Limit", self.ctx_spin, None),
            ("clock", "Request Timeout (s)", self.timeout_spin, None),
            ("ai_testing", "Max AI Actions", self.max_actions_spin, None),
            ("clock", "Replay Step Delay (s)", self.replay_delay_spin, None),
            ("eye", "Vision", self.vision_chk, None),
            ("globe", "Browser Engine", make_icon_input(self.browser_combo, "globe"), None),
            ("palette", "Theme", make_icon_input(self.theme_combo, "palette"), None),
            ("lock", "Master Reset PIN", self.reset_pin_chk, None),
        ]

        for r_idx, (ic_name, label_txt, field_widget, extra_btn) in enumerate(rows):
            lbl_box = QHBoxLayout()
            lbl_box.setSpacing(8)
            ic_lbl = QLabel()
            ic_lbl.setPixmap(svg_pixmap(ic_name, "#94a3b8", 16))
            txt_lbl = QLabel(label_txt)
            txt_lbl.setObjectName("CardLabel")
            lbl_box.addWidget(ic_lbl)
            lbl_box.addWidget(txt_lbl)
            lbl_box.addStretch()
            grid.addLayout(lbl_box, r_idx, 0)
            grid.addWidget(field_widget, r_idx, 1)
            if extra_btn is not None:
                grid.addWidget(extra_btn, r_idx, 2)

        grid.setColumnStretch(1, 1)
        card_lay.addLayout(grid)
        card_lay.addSpacing(8)

        btn_row = QHBoxLayout()
        test_btn = QPushButton(" Test Connection")
        test_btn.setObjectName("SecondaryButton")
        test_btn.setIcon(svg_icon("wifi", "#e2e8f0", 15))
        test_btn.clicked.connect(self._test_connection)

        self.conn_pill = make_status_pill("READY")
        pill_lbl = self.conn_pill.findChild(QLabel, "StatusPill")
        if pill_lbl is not None:
            pill_lbl.setText("Not tested")

        backup_btn = QPushButton(" Backup Data")
        backup_btn.setObjectName("SecondaryButton")
        backup_btn.clicked.connect(self._backup)

        restore_btn = QPushButton(" Restore Data")
        restore_btn.setObjectName("SecondaryButton")
        restore_btn.clicked.connect(self._restore)

        pin_btn = QPushButton(" Change Reset PIN...")
        pin_btn.setObjectName("SecondaryButton")
        pin_btn.clicked.connect(self._change_pin)

        reset_btn = QPushButton(" Master Reset...")
        reset_btn.setObjectName("DangerButton")
        reset_btn.clicked.connect(self._master_reset)

        save_btn = QPushButton(" Apply Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(svg_icon("check_circle", "#ffffff", 15))
        save_btn.clicked.connect(self._apply)

        btn_row.addWidget(test_btn)
        btn_row.addWidget(self.conn_pill)
        btn_row.addWidget(backup_btn)
        btn_row.addWidget(restore_btn)
        btn_row.addWidget(pin_btn)
        btn_row.addWidget(reset_btn)
        btn_row.addStretch()
        btn_row.addWidget(save_btn)
        card_lay.addLayout(btn_row)

        root.addWidget(card)

        # Sidebar Menus visibility toggles (UI-only hide/show; keeps all features active)
        self._nav_checks: dict[str, QCheckBox] = {}
        labels = nav_labels or [
            "Dashboard",
            "AI Test Assistant",
            "Projects",
            "Test Cases",
            "Test Suites",
            "Test Data",
            "History",
            "Reports",
            "Safety",
        ]
        hidden = hidden_nav_tabs or set()
        menu_card, menu_lay = make_card("Sidebar Menus (Show / Hide UI Tabs)", icon_name="list")
        menu_grid = QGridLayout()
        menu_grid.setHorizontalSpacing(24)
        menu_grid.setVerticalSpacing(8)
        for i, lbl in enumerate(labels):
            chk = QCheckBox(lbl)
            chk.setChecked(lbl not in hidden)
            chk.toggled.connect(
                lambda checked, name=lbl: (
                    self.on_nav_visibility_change(name, checked)
                    if self.on_nav_visibility_change is not None
                    else None
                )
            )
            self._nav_checks[lbl] = chk
            menu_grid.addWidget(chk, i // 3, i % 3)
        settings_chk = QCheckBox("Settings (always visible)")
        settings_chk.setChecked(True)
        settings_chk.setEnabled(False)
        menu_grid.addWidget(settings_chk, len(labels) // 3, len(labels) % 3)
        menu_lay.addLayout(menu_grid)
        root.addWidget(menu_card)

        root.addStretch()

    def _apply(self) -> None:
        self.settings.ollama.base_url = self.url_input.text().strip()
        self.settings.ollama.text_model = self.text_model.currentText().strip()
        self.settings.ollama.vision_model = self.vision_model.currentText().strip()
        self.settings.ollama.temperature = self.temp_spin.value()
        self.settings.ollama.context_limit = self.ctx_spin.value()
        self.settings.ollama.request_timeout_sec = float(self.timeout_spin.value())
        self.settings.ollama.enable_vision = self.vision_chk.isChecked()
        self.settings.execution.max_actions = self.max_actions_spin.value()
        self.settings.execution.replay_step_delay_sec = float(self.replay_delay_spin.value())
        self.settings.execution.browser_type = self.browser_combo.currentText()
        want_pin = self.reset_pin_chk.isChecked()
        if self.settings.execution.require_reset_pin and not want_pin:
            # Turning the safeguard off must itself be protected by the PIN (when one exists).
            svc = MasterResetService(self.db or DatabaseManager())
            if svc.pin_is_set():
                entered, ok = QInputDialog.getText(
                    self, "PIN Required", "Enter the Master Reset PIN to disable it:", QLineEdit.EchoMode.Password
                )
                if not ok or not svc.verify_pin(entered):
                    if ok:
                        QMessageBox.warning(self, "Invalid PIN", "Incorrect PIN. The PIN requirement stays enabled.")
                    self.reset_pin_chk.setChecked(True)
                    want_pin = True
        self.settings.execution.require_reset_pin = want_pin
        QMessageBox.information(self, "Settings Applied", "Settings updated for upcoming test runs.")

    def _backup(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Backup", "recordonce_backup.zip", "ZIP (*.zip)")
        if path:
            out = BackupService().export_backup(Path(path))
            QMessageBox.information(self, "Backup Saved", f"Backup exported to:\n{out}")

    def _restore(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Restore Backup", "", "ZIP (*.zip)")
        if not path:
            return
        ans = QMessageBox.question(
            self,
            "Restore Backup?",
            "Restoring overwrites your current database, projects and reports with the contents of this backup.\n\n"
            "Consider taking a backup first. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            restored = BackupService().restore_backup(Path(path))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Restore Failed", f"Could not restore this backup:\n{exc}")
            return
        QMessageBox.information(self, "Restored", f"Restored {len(restored)} file(s). Restart app to reload DB.")

    def _change_pin(self) -> None:
        svc = MasterResetService(self.db or DatabaseManager())
        current = None
        if svc.pin_is_set():
            current, ok = QInputDialog.getText(
                self, "Current PIN", "Enter the current Master Reset PIN:", QLineEdit.EchoMode.Password
            )
            if not ok:
                return
            if not svc.verify_pin(current):
                QMessageBox.warning(self, "Invalid PIN", "Incorrect PIN.")
                return
        if prompt_new_pin(self, svc, current) is not None:
            QMessageBox.information(self, "PIN Saved", "The Master Reset PIN was updated.")

    def _master_reset(self) -> None:
        db = self.db or DatabaseManager()
        dlg = MasterResetDialog(db, self, require_pin=self.reset_pin_chk.isChecked())
        if dlg.exec() and self.on_master_reset:
            self.on_master_reset()

    def _test_connection(self) -> None:
        self._apply()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)  # health_check blocks up to the request timeout
        try:
            ok, msg = OllamaClient(self.settings.ollama).health_check()
        finally:
            QApplication.restoreOverrideCursor()
        pill_lbl = self.conn_pill.findChild(QLabel, "StatusPill")
        if pill_lbl is not None:
            pill_lbl.setText("Connected to Ollama" if ok else "Connection Failed")
            pill_lbl.setProperty("status", "PASS" if ok else "ERROR")
            pill_lbl.style().unpolish(pill_lbl)
            pill_lbl.style().polish(pill_lbl)
        if ok:
            QMessageBox.information(self, "Ollama Connected", msg)
        else:
            QMessageBox.warning(self, "Ollama Connection Issue", msg)

    def _refresh_models(self) -> None:
        self.settings.ollama.base_url = self.url_input.text().strip()
        try:
            models = OllamaClient(self.settings.ollama).list_models()
            cur_t = self.text_model.currentText()
            cur_v = self.vision_model.currentText()
            self.text_model.clear()
            self.vision_model.clear()
            self.text_model.addItems(models)
            self.vision_model.addItems(models)
            self.text_model.setCurrentText(cur_t)
            self.vision_model.setCurrentText(cur_v)
            QMessageBox.information(self, "Models Refreshed", f"Found {len(models)} models.")
        except OllamaError as exc:
            QMessageBox.warning(self, "Refresh Failed", str(exc))
