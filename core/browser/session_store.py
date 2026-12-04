"""Playwright authenticated session storage and reuse helper."""

from __future__ import annotations

from pathlib import Path
from playwright.sync_api import BrowserContext

from config.settings import STORAGE_DIR


SESSIONS_DIR = STORAGE_DIR / "sessions"


class SessionStore:
    """Saves and loads Playwright storage_state JSON files for authenticated session reuse."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or SESSIONS_DIR
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, session_name: str) -> Path:
        safe = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in session_name.strip()) or "default"
        return self.base_dir / f"{safe}.json"

    def exists(self, session_name: str) -> bool:
        return self.path_for(session_name).exists()

    def save_context_state(self, context: BrowserContext, session_name: str) -> Path:
        target = self.path_for(session_name)
        context.storage_state(path=str(target))
        try:  # session files contain live cookies/tokens: owner-only access (best effort; no-op on Windows ACLs)
            target.chmod(0o600)
        except OSError:
            pass
        return target

    def clear(self, session_name: str) -> None:
        p = self.path_for(session_name)
        if p.exists():
            p.unlink()
