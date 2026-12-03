"""Application and Ollama Settings screen (Section 5)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ai.ollama.client import OllamaClient, OllamaError
from config.settings import AppSettings
from ui.components.widgets import make_card


class SettingsScreen(QWidget):
    """Configure Ollama server, models, execution bounds, and theme."""

    def __init__(
        self,
        settings: AppSettings,
        on_theme_change: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.on_theme_change = on_theme_change

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        card, card_lay = make_card("Ollama & Execution Configuration")
        form = QFormLayout()
        form.setSpacing(10)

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

        self.vision_chk = QCheckBox("Enable Vision Analysis (qwen2.5vl:7b)")
        self.vision_chk.setChecked(self.settings.ollama.enable_vision)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light"])
        self.theme_combo.currentTextChanged.connect(self.on_theme_change)

        form.addRow("Ollama Server URL", self.url_input)
        form.addRow("Text Model", self.text_model)
        form.addRow("Vision Model", self.vision_model)
        form.addRow("Temperature", self.temp_spin)
        form.addRow("Context Limit", self.ctx_spin)
        form.addRow("Request Timeout (s)", self.timeout_spin)
        form.addRow("Max AI Actions", self.max_actions_spin)
        form.addRow("Vision", self.vision_chk)
        form.addRow("Theme", self.theme_combo)
        card_lay.addLayout(form)

        btn_row = QHBoxLayout()
        test_btn = QPushButton("Test Connection")
        test_btn.setObjectName("SecondaryButton")
        test_btn.clicked.connect(self._test_connection)

        refresh_btn = QPushButton("Refresh Models")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.clicked.connect(self._refresh_models)

        save_btn = QPushButton("Apply Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._apply)

        btn_row.addWidget(test_btn)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        btn_row.addWidget(save_btn)
        card_lay.addLayout(btn_row)

        root.addWidget(card)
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
        QMessageBox.information(self, "Settings Applied", "Settings updated for upcoming test runs.")

    def _test_connection(self) -> None:
        self._apply()
        ok, msg = OllamaClient(self.settings.ollama).health_check()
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
