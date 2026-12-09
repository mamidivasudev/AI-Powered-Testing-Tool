"""Backup and restore bundle service (Milestone 8). Never exports raw OS Keyring passwords."""

from __future__ import annotations

import zipfile
from pathlib import Path

from config.settings import STORAGE_DIR


BACKUP_TOP_LEVEL_FILES = frozenset({"recordonce.db", "projects.json"})


class BackupService:
    """Create and restore ZIP backups of SQLite DB, projects.json, and reports."""

    def __init__(self, storage_dir: Path | None = None) -> None:
        self.storage_dir = storage_dir or STORAGE_DIR

    def export_backup(self, dest_zip: Path) -> Path:
        dest_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in ("recordonce.db", "projects.json"):
                f = self.storage_dir / name
                if f.is_file():
                    zf.write(f, arcname=name)
            rep_dir = self.storage_dir / "reports"
            if rep_dir.is_dir():
                for p in rep_dir.glob("report_*.json"):
                    zf.write(p, arcname=f"reports/{p.name}")
        return dest_zip

    def restore_backup(self, src_zip: Path) -> list[str]:
        restored: list[str] = []
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        root = self.storage_dir.resolve()
        with zipfile.ZipFile(src_zip, "r") as zf:
            for info in zf.infolist():
                member = info.filename
                if info.is_dir() or not self._is_allowed_member(member):
                    continue
                target = (root / member).resolve()
                # Containment check: absolute paths / drive letters / symlink tricks must not escape storage.
                if root != target and root not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info))
                restored.append(member)
        return restored

    @staticmethod
    def _is_allowed_member(member: str) -> bool:
        """Only the artefacts export_backup() produces may be restored."""
        norm = member.replace("\\", "/")
        if norm.startswith("/") or ":" in norm.split("/", 1)[0] or ".." in norm.split("/"):
            return False
        if norm in BACKUP_TOP_LEVEL_FILES:
            return True
        parts = norm.split("/")
        return len(parts) == 2 and parts[0] == "reports" and parts[1].startswith("report_") and parts[1].endswith(".json")
