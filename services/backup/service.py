"""Backup and restore bundle service (Milestone 8). Never exports raw OS Keyring passwords."""

from __future__ import annotations

import zipfile
from pathlib import Path

from config.settings import STORAGE_DIR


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
        with zipfile.ZipFile(src_zip, "r") as zf:
            for member in zf.namelist():
                if ".." in Path(member).parts:
                    continue
                target = self.storage_dir / member
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(member))
                restored.append(member)
        return restored
