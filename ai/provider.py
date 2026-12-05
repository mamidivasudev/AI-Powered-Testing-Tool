"""Local AI provider abstraction keeping Ollama as default (Milestone 6)."""

from __future__ import annotations

from typing import Any, Protocol

from ai.ollama.client import OllamaClient
from config.settings import OllamaConfig


class AIProvider(Protocol):
    """Provider-agnostic interface for local/authorized LLM backends."""

    def chat_json(self, messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]: ...
    def health_check(self) -> tuple[bool, str]: ...
    def list_models(self) -> list[str]: ...


class OllamaAIProvider:
    """Default local AI provider backed by OllamaClient."""

    def __init__(self, config: OllamaConfig | None = None) -> None:
        self.config = config or OllamaConfig()
        self.client = OllamaClient(self.config)

    def chat_json(self, messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]:
        return self.client.chat_json(messages, **kwargs)

    def health_check(self) -> tuple[bool, str]:
        return self.client.health_check()

    def list_models(self) -> list[str]:
        return self.client.list_models()
