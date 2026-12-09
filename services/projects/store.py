"""JSON-backed Project and Environment store (Sections 9, 10) until SQLite in Phase 4."""

from __future__ import annotations

import json
from pathlib import Path
from pydantic import BaseModel, Field

from config.settings import STORAGE_DIR


class EnvironmentProfile(BaseModel):
    """Environment configuration with safety defaults."""

    name: str
    base_url: str = "http://127.0.0.1:8000"
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    allowed_asset_hosts: list[str] = Field(
        default_factory=lambda: ["*.gstatic.com", "*.googleapis.com", "*.firebaseio.com", "*.firebaseapp.com"]
    )
    read_only: bool = False
    allow_destructive: bool = False
    require_approval_for_sensitive: bool = False


class ProjectProfile(BaseModel):
    """Testing project with independent environments."""

    name: str
    app_name: str = ""
    description: str = ""
    owner: str = "QA Team"
    default_model: str = "qwen2.5:7b"
    environments: list[EnvironmentProfile] = Field(default_factory=list)


def default_projects() -> list[ProjectProfile]:
    """Seed default Hospital Management System project with 6 standard environments."""
    return [
        ProjectProfile(
            name="Hospital Management",
            app_name="RecordOnce HMS Demo",
            description="Synthetic Hospital Management System for autonomous AI testing.",
            owner="QA Engineering",
            default_model="qwen2.5:7b",
            environments=[
                EnvironmentProfile(name="Local", base_url="http://127.0.0.1:8000/login"),
                EnvironmentProfile(name="Development", base_url="http://localhost:8000/login"),
                EnvironmentProfile(name="QA", base_url="http://127.0.0.1:8000/login"),
                EnvironmentProfile(name="UAT", base_url="http://127.0.0.1:8000/login", require_approval_for_sensitive=True),
                EnvironmentProfile(name="Staging", base_url="http://127.0.0.1:8000/login", require_approval_for_sensitive=True),
                EnvironmentProfile(
                    name="Production",
                    base_url="http://127.0.0.1:8000/login",
                    read_only=True,
                    allow_destructive=False,
                    require_approval_for_sensitive=True,
                ),
            ],
        )
    ]


class ProjectStore:
    """Loads and persists projects & environments to local JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (STORAGE_DIR / "projects.json")

    def load(self) -> list[ProjectProfile]:
        if not self.path.exists():
            projects = default_projects()
            self.save(projects)
            return projects
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [ProjectProfile(**item) for item in raw]
        except Exception:  # noqa: BLE001
            # Keep the unreadable file for manual recovery instead of silently overwriting it on the next save.
            try:
                self.path.replace(self.path.with_suffix(".json.corrupt"))
            except OSError:
                pass
            return default_projects()

    def save(self, projects: list[ProjectProfile]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [p.model_dump() for p in projects]
        # Atomic write: a crash mid-save must never leave a truncated projects.json.
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)
