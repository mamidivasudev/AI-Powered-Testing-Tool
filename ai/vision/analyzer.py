"""Vision AI understanding using qwen2.5vl:7b (Section 27)."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any
import httpx
from pydantic import BaseModel, Field

from ai.ollama.client import OllamaClient, OllamaConnectionError, OllamaResponseError, OllamaTimeoutError
from config.settings import OllamaConfig


class VisionObservation(BaseModel):
    """Visual analysis result; explicitly marked as unverified AI observation."""

    summary: str
    detected_elements: list[str] = Field(default_factory=list)
    visible_errors: list[str] = Field(default_factory=list)
    is_verified_fact: bool = False


class VisionAnalyzer:
    """Calls Ollama vision model (qwen2.5vl:7b) on screenshots when DOM is insufficient."""

    def __init__(self, config: OllamaConfig | None = None) -> None:
        self.config = config or OllamaConfig()

    def analyze_screenshot(self, image_path: Path, question: str) -> VisionObservation:
        if not image_path.exists():
            raise FileNotFoundError(f"Screenshot not found: {image_path}")
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        payload: dict[str, Any] = {
            "model": self.config.vision_model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.0},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a QA visual inspector. Return JSON with keys: "
                        '"summary" (string), "detected_elements" (list of strings), '
                        '"visible_errors" (list of strings). '
                        "Only report what is visually visible in the screenshot."
                    ),
                },
                {
                    "role": "user",
                    "content": question,
                    "images": [b64],
                },
            ],
        }
        base = self.config.base_url.rstrip("/")
        try:
            resp = httpx.post(
                f"{base}/api/chat",
                json=payload,
                timeout=self.config.request_timeout_sec,
            )
            resp.raise_for_status()
            raw = OllamaClient._parse_json_content(resp.json()["message"]["content"])
            return VisionObservation(
                summary=str(raw.get("summary", "")),
                detected_elements=[str(x) for x in raw.get("detected_elements", [])],
                visible_errors=[str(x) for x in raw.get("visible_errors", [])],
                is_verified_fact=False,
            )
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(f"Vision request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(f"Vision connection failed: {exc}") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise OllamaResponseError(f"Invalid vision response: {exc}") from exc
