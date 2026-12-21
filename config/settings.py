"""Application configuration for RecordOnce AI."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no extra dependency). Real environment variables win."""
    try:
        if not path.is_file():
            return
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)
    except OSError:
        pass


_load_dotenv(BASE_DIR / ".env")

# RECORDONCE_STORAGE_DIR lets tests (or users) relocate all runtime data.
STORAGE_DIR = Path(os.getenv("RECORDONCE_STORAGE_DIR") or (BASE_DIR / "storage"))
SCREENSHOTS_DIR = STORAGE_DIR / "screenshots"
REPORTS_DIR = STORAGE_DIR / "reports"
LOGS_DIR = STORAGE_DIR / "logs"
TRACES_DIR = STORAGE_DIR / "traces"


class OllamaConfig(BaseModel):
    """Settings for the Ollama LLM server."""

    base_url: str = Field(
        default_factory=lambda: os.getenv(
            "RECORDONCE_OLLAMA_URL", "http://10.10.10.66:8085/"
        )
    )
    text_model: str = Field(
        default_factory=lambda: os.getenv("RECORDONCE_TEXT_MODEL", "qwen2.5:7b")
    )
    vision_model: str = Field(
        default_factory=lambda: os.getenv("RECORDONCE_VISION_MODEL", "qwen2.5vl:7b")
    )
    embed_model: str = Field(
        default_factory=lambda: os.getenv("RECORDONCE_EMBED_MODEL", "nomic-embed-text")
    )
    temperature: float = 0.0
    context_limit: int = 8192
    request_timeout_sec: float = Field(
        default_factory=lambda: float(os.getenv("RECORDONCE_REQUEST_TIMEOUT_SEC", "90"))
    )
    enable_vision: bool = False
    keep_alive: str = "10m"


class ExecutionConfig(BaseModel):
    """Settings for browser execution, safety, and loop prevention."""

    headless: bool = Field(
        default_factory=lambda: os.getenv("RECORDONCE_HEADLESS", "false").lower() == "true"
    )
    browser_type: str = "chromium"
    viewport_width: int = 1280
    viewport_height: int = 720
    max_actions: int = Field(
        default_factory=lambda: int(os.getenv("RECORDONCE_MAX_ACTIONS", "50"))
    )
    # Auto Explore cancels one XHR/fetch reply bigger than this (MB): drawing it would freeze the browser. 0 = off.
    max_response_mb: float = Field(
        default_factory=lambda: float(os.getenv("RECORDONCE_MAX_RESPONSE_MB", "20"))
    )
    max_duration_sec: float = Field(
        default_factory=lambda: float(os.getenv("RECORDONCE_MAX_DURATION_SEC", "180"))
    )
    max_ai_retries: int = 3
    action_timeout_ms: int = 5000
    navigation_timeout_ms: int = 15000
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    allowed_asset_hosts: list[str] = Field(
        default_factory=lambda: [
            "*.gstatic.com", "*.googleapis.com", "*.firebaseio.com", "*.firebaseapp.com",
            "www.google.com", "www.recaptcha.net",  # reCAPTCHA on login pages
        ]
    )
    allowed_methods: list[str] = Field(default_factory=lambda: ["GET", "HEAD", "OPTIONS", "POST"])
    blocked_endpoint_patterns: list[str] = Field(
        default_factory=lambda: [
            "/delete", "/remove", "/drop", "/truncate", "/destroy", "/purge",
            "/cleanup", "/clean-up", "/wipe", "/erase", "/deactivate", "/terminate",
        ]
    )
    allow_login: bool = True
    allow_form_submit: bool = True
    allow_destructive: bool = False
    require_approval_for_sensitive: bool = False
    # Read-only environments (e.g. Production): only GET/HEAD/OPTIONS plus login/search requests.
    read_only: bool = False
    # Save a Playwright trace (zip) for runs that do not PASS.
    record_trace: bool = True
    max_consecutive_failures: int = 5
    # Record & Replay settings
    replay_step_timeout_sec: float = 15.0
    replay_step_delay_sec: float = Field(
        default_factory=lambda: float(os.getenv("RECORDONCE_REPLAY_STEP_DELAY_SEC", "1.5"))
    )
    allow_ai_fallback: bool = True
    heal_min_confidence: float = 0.8
    healing_policy: str = "auto_low_risk"  # disabled | suggest_only | require_approval | auto_low_risk
    auto_save_recording_on_pass: bool = True
    require_reset_pin: bool = True


class AppSettings(BaseModel):
    """Top-level application settings."""

    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)

    def ensure_storage_dirs(self) -> None:
        """Create local storage directories if they do not exist."""
        for directory in (STORAGE_DIR, SCREENSHOTS_DIR, REPORTS_DIR, LOGS_DIR, TRACES_DIR):
            directory.mkdir(parents=True, exist_ok=True)
