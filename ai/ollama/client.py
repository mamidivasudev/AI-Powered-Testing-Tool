"""Ollama HTTP client with structured JSON responses and graceful error handling."""

from __future__ import annotations

import json
import re
from typing import Any
import httpx

from config.settings import OllamaConfig


class OllamaError(RuntimeError):
    """Base error for Ollama communication failures."""


class OllamaConnectionError(OllamaError):
    """Raised when the Ollama server cannot be reached."""


class OllamaTimeoutError(OllamaError):
    """Raised when an Ollama request times out."""


class OllamaResponseError(OllamaError):
    """Raised when Ollama returns an invalid or unparseable response."""


class OllamaClient:
    """Synchronous HTTPX client for the Ollama REST API."""

    def __init__(self, config: OllamaConfig | None = None) -> None:
        self.config = config or OllamaConfig()
        self._http: httpx.Client | None = None

    def _client(self) -> httpx.Client:
        """Reuse one connection pool instead of opening a new connection per request."""
        if self._http is None or self._http.is_closed:
            self._http = httpx.Client(timeout=self.config.request_timeout_sec)
        return self._http

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    @property
    def _base(self) -> str:
        return self.config.base_url.rstrip("/")

    def list_models(self) -> list[str]:
        """Fetch installed model names from `/api/tags`."""
        try:
            resp = self._client().get(f"{self._base}/api/tags", timeout=10.0)
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", []) if "name" in m]
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(f"Timed out connecting to Ollama at {self._base}") from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(f"Failed to connect to Ollama at {self._base}: {exc}") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise OllamaResponseError(f"Invalid model list response from Ollama: {exc}") from exc

    def health_check(self) -> tuple[bool, str]:
        """Check server reachability and whether the configured text model is available."""
        try:
            models = self.list_models()
        except OllamaError as exc:
            return False, str(exc)
        if self.config.text_model not in models and f"{self.config.text_model}:latest" not in models:
            return False, f"Connected, but model '{self.config.text_model}' not found in {models}"
        return True, f"Connected ({len(models)} models available)"

    def chat_json(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float | None = None,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a chat request expecting a JSON object response.

        If `schema` is given it is passed as Ollama's structured-output `format`, which
        constrains the model to valid JSON of that shape (far fewer malformed tool calls).
        """
        target_model = model or self.config.text_model
        temp = self.config.temperature if temperature is None else temperature
        payload = {
            "model": target_model,
            "stream": False,
            "format": schema if schema else "json",
            "keep_alive": self.config.keep_alive,
            "options": {
                "temperature": temp,
                "num_ctx": self.config.context_limit,
            },
            "messages": messages,
        }
        try:
            resp = self._client().post(
                f"{self._base}/api/chat",
                json=payload,
                timeout=self.config.request_timeout_sec,
            )
            resp.raise_for_status()
            body = resp.json()
            content = body["message"]["content"]
            return self._parse_json_content(content)
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                f"Ollama chat timed out after {self.config.request_timeout_sec}s"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise OllamaResponseError(
                f"Ollama returned HTTP {exc.response.status_code}: {exc.response.text[:300]}"
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(f"Ollama connection error: {exc}") from exc
        except (KeyError, TypeError) as exc:
            raise OllamaResponseError(f"Unexpected Ollama response structure: {exc}") from exc

    @staticmethod
    def _parse_json_content(content: str) -> dict[str, Any]:
        cleaned = content.strip()
        fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.DOTALL | re.IGNORECASE)
        if fenced:
            cleaned = fenced.group(1).strip()
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            # Fallback: model wrapped JSON in prose -> take the first balanced {...} object.
            extracted = OllamaClient._first_json_object(cleaned)
            if extracted is None:
                raise OllamaResponseError(f"AI did not return valid JSON: {cleaned[:200]}") from exc
            try:
                parsed = json.loads(extracted)
            except json.JSONDecodeError as exc2:
                raise OllamaResponseError(f"AI did not return valid JSON: {cleaned[:200]}") from exc2
        if not isinstance(parsed, dict):
            raise OllamaResponseError(f"Expected JSON object from AI, got {type(parsed).__name__}")
        return parsed

    @staticmethod
    def _first_json_object(text: str) -> str | None:
        start = text.find("{")
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(text)):
                ch = text[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return text[start : i + 1]
            start = text.find("{", start + 1)
        return None
