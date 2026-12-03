"""Application configuration for RecordOnce AI."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"
SCREENSHOTS_DIR = STORAGE_DIR / "screenshots"
REPORTS_DIR = STORAGE_DIR / "reports"
LOGS_DIR = STORAGE_DIR / "logs"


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


class ExecutionConfig(BaseModel):
    """Settings for browser execution, safety, and loop prevention."""

    headless: bool = Field(
        default_factory=lambda: os.getenv("RECORDONCE_HEADLESS", "false").lower() == "true"
    )
    browser_type: str = "chromium"
    max_actions: int = Field(
        default_factory=lambda: int(os.getenv("RECORDONCE_MAX_ACTIONS", "20"))
    )
    max_duration_sec: float = Field(
        default_factory=lambda: float(os.getenv("RECORDONCE_MAX_DURATION_SEC", "180"))
    )
    max_ai_retries: int = 3
    action_timeout_ms: int = 5000
    navigation_timeout_ms: int = 15000
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    allowed_asset_hosts: list[str] = Field(default_factory=list)
    allowed_methods: list[str] = Field(default_factory=lambda: ["GET", "HEAD", "OPTIONS", "POST"])
    blocked_endpoint_patterns: list[str] = Field(
        default_factory=lambda: ["/delete", "/remove", "/drop", "/truncate", "/destroy", "/purge"]
    )
    allow_login: bool = True
    allow_form_submit: bool = True
    allow_destructive: bool = False
    require_approval_for_sensitive: bool = False


class AppSettings(BaseModel):
    """Top-level application settings."""

    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)

    def ensure_storage_dirs(self) -> None:
        """Create local storage directories if they do not exist."""
        for directory in (STORAGE_DIR, SCREENSHOTS_DIR, REPORTS_DIR, LOGS_DIR):
            directory.mkdir(parents=True, exist_ok=True)
