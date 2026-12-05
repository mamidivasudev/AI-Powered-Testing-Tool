"""Projects and Environments management screen matching the reference UI."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from services.projects.store import EnvironmentProfile, ProjectProfile, ProjectStore
from ui.components.widgets import make_card, make_icon_input, make_page_header
from ui.themes.icons import svg_icon


class ProjectsScreen(QWidget):
    """Manage testing projects and environment safety policies."""

    def __init__(
        self,
        project_store: ProjectStore,
        on_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
        db=None,
    ) -> None:
        super().__init__(parent)
        self.store = project_store
        self.on_changed = on_changed
        self.db = db
        self.projects: list[ProjectProfile] = []
        self._filtered_indices: list[int] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        builds_btn = QPushButton(" Builds & Releases")
        builds_btn.setObjectName("OutlinePurpleButton")
        builds_btn.clicked.connect(self._open_builds)

        new_proj_focus_btn = QPushButton(" New Project")
        new_proj_focus_btn.setObjectName("PrimaryButton")
        new_proj_focus_btn.setIcon(svg_icon("plus", "#ffffff", 15))
        new_proj_focus_btn.setIconSize(QSize(15, 15))
        new_proj_focus_btn.clicked.connect(lambda: self.new_proj_name.setFocus())

        root.addLayout(
            make_page_header(
                "Projects & Environments",
                "Manage testing projects and environment safety policies",
                "projects",
                right_widgets=[builds_btn, new_proj_focus_btn],
            )
        )

        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Left: Project list + search + add
        p_card, p_lay = make_card("Projects", icon_name="projects")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search projects...")
        self.search_input.textChanged.connect(self._apply_filter)
        p_lay.addWidget(make_icon_input(self.search_input, "search"))

        self.proj_list = QListWidget()
        self.proj_list.currentRowChanged.connect(self._on_project_selected)
        p_lay.addWidget(self.proj_list, stretch=1)

        self.new_proj_name = QLineEdit()
        self.new_proj_name.setPlaceholderText("New project name...")
        p_lay.addWidget(make_icon_input(self.new_proj_name, "plus"))
        add_btn = QPushButton(" Create Project")
        add_btn.setObjectName("PrimaryButton")
        add_btn.setIcon(svg_icon("plus", "#ffffff", 15))
        add_btn.clicked.connect(self._create_project)
        p_lay.addWidget(add_btn)
        cols.addWidget(p_card, stretch=1)

        # Middle: Environments list
        e_card, e_lay = make_card("Environments", icon_name="globe")
        self.env_list = QListWidget()
        self.env_list.currentRowChanged.connect(self._on_env_selected)
        e_lay.addWidget(self.env_list)
        cols.addWidget(e_card, stretch=1)

        # Right: Environment editor
        ed_card, ed_lay = make_card("Environment Policy", icon_name="safety")
        self.env_url = QLineEdit()
        self.env_url.setPlaceholderText("https://app.example.com")
        self.env_hosts = QLineEdit()
        self.env_hosts.setPlaceholderText("localhost, 127.0.0.1")
        self.env_asset_hosts = QLineEdit()
        self.env_asset_hosts.setPlaceholderText("cdn.example.com")
        self.env_readonly = QCheckBox("Read-Only (e.g. Production)")
        self.env_approval = QCheckBox("Require Human Approval for Sensitive Actions")
        self.env_destructive = QCheckBox("Allow Destructive Actions (Not Recommended)")

        for lbl, w, ic in [
            ("Base URL", self.env_url, "globe"),
            ("Allowed Navigation Hosts (comma-separated)", self.env_hosts, "safety"),
            ("Allowed Asset/CDN Hosts (comma-separated)", self.env_asset_hosts, "code"),
        ]:
            field_lbl = QLabel(lbl)
            field_lbl.setObjectName("CardLabel")
            ed_lay.addWidget(field_lbl)
            ed_lay.addWidget(make_icon_input(w, ic))

        ed_lay.addSpacing(6)
        ed_lay.addWidget(self.env_readonly)
        ed_lay.addWidget(self.env_approval)
        ed_lay.addWidget(self.env_destructive)
        ed_lay.addSpacing(8)

        save_btn = QPushButton(" Save Environment Policy")
        save_btn.setObjectName("PrimaryButton")
        save_btn.setIcon(svg_icon("save", "#ffffff", 15))
        save_btn.clicked.connect(self._save_env)
        ed_lay.addWidget(save_btn)
        ed_lay.addStretch()
        cols.addWidget(ed_card, stretch=2)

        root.addLayout(cols, stretch=1)
        self.reload()

    def _open_builds(self) -> None:
        if self.db is None:
            return
        from ui.screens.quality import BuildsDialog

        BuildsDialog(self.db, self).exec()

    def reload(self) -> None:
        self.projects = self.store.load()
        self._apply_filter(self.search_input.text())

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()
        self.proj_list.clear()
        self._filtered_indices = []
        for idx, p in enumerate(self.projects):
            if not q or q in p.name.lower():
                self._filtered_indices.append(idx)
                self.proj_list.addItem(f"{p.name}  ({len(p.environments)} envs)")
        if self._filtered_indices:
            self.proj_list.setCurrentRow(0)

    def _current_project_index(self) -> int:
        row = self.proj_list.currentRow()
        if 0 <= row < len(self._filtered_indices):
            return self._filtered_indices[row]
        return -1

    def _on_project_selected(self, _row: int) -> None:
        self.env_list.clear()
        idx = self._current_project_index()
        if 0 <= idx < len(self.projects):
            for e in self.projects[idx].environments:
                tag = " [Read-Only]" if e.read_only else ""
                self.env_list.addItem(f"{e.name}{tag}")
            if self.projects[idx].environments:
                self.env_list.setCurrentRow(0)

    def _on_env_selected(self, env_idx: int) -> None:
        p_idx = self._current_project_index()
        if 0 <= p_idx < len(self.projects) and 0 <= env_idx < len(self.projects[p_idx].environments):
            env = self.projects[p_idx].environments[env_idx]
            self.env_url.setText(env.base_url)
            self.env_hosts.setText(",".join(env.allowed_hosts))
            self.env_asset_hosts.setText(",".join(env.allowed_asset_hosts))
            self.env_readonly.setChecked(env.read_only)
            self.env_approval.setChecked(env.require_approval_for_sensitive)
            self.env_destructive.setChecked(env.allow_destructive)

    def _create_project(self) -> None:
        name = self.new_proj_name.text().strip()
        if not name:
            return
        self.projects.append(
            ProjectProfile(
                name=name,
                environments=[
                    EnvironmentProfile(name="Local"),
                    EnvironmentProfile(name="QA"),
                    EnvironmentProfile(name="Production", read_only=True, require_approval_for_sensitive=True),
                ],
            )
        )
        self.store.save(self.projects)
        self.new_proj_name.clear()
        self.reload()
        if self.on_changed:
            self.on_changed()

    def _save_env(self) -> None:
        p_idx = self._current_project_index()
        e_idx = self.env_list.currentRow()
        if not (0 <= p_idx < len(self.projects) and 0 <= e_idx < len(self.projects[p_idx].environments)):
            return
        env = self.projects[p_idx].environments[e_idx]
        env.base_url = self.env_url.text().strip()
        env.allowed_hosts = [h.strip() for h in self.env_hosts.text().split(",") if h.strip()]
        env.allowed_asset_hosts = [h.strip() for h in self.env_asset_hosts.text().split(",") if h.strip()]
        env.read_only = self.env_readonly.isChecked()
        env.require_approval_for_sensitive = self.env_approval.isChecked()
        env.allow_destructive = self.env_destructive.isChecked() and not env.read_only
        self.store.save(self.projects)
        if self.on_changed:
            self.on_changed()
        QMessageBox.information(self, "Saved", f"Saved policy for {self.projects[p_idx].name} / {env.name}.")
