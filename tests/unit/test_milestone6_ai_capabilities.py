"""Milestone 6 tests: AIProvider, AITestCaseGenerator, AppDiscovery, ExploratoryRunner."""

from __future__ import annotations

from ai.generation.test_generator import AITestCaseGenerator
from ai.provider import OllamaAIProvider
from config.settings import AppSettings
from core.agent.discovery import AppDiscovery
from core.agent.exploratory import ExploratoryRunner
from demo_application.server import HMSDemoServer


def test_ai_test_case_generator_with_mock_provider_and_offline_fallback() -> None:
    class MockProvider:
        def chat_json(self, messages, **kwargs):
            return {
                "cases": [
                    {
                        "name": "Generated Valid Login",
                        "test_type": "Positive",
                        "priority": "High",
                        "instruction": "Log in with valid creds",
                        "expected_results": "Welcome to HMS Dashboard",
                        "assumptions": ["Demo user exists"],
                    }
                ]
            }

        def health_check(self):
            return True, "ok"

        def list_models(self):
            return ["qwen2.5:7b"]

    gen = AITestCaseGenerator(provider=MockProvider())
    cases = gen.generate_from_requirement("User Login", acceptance_criteria="Welcome to HMS Dashboard")
    assert len(cases) == 1
    assert cases[0].requires_review is True
    assert cases[0].lifecycle_status == "Draft"

    # Offline fallback still generates Positive, Negative, Boundary drafts
    offline = AITestCaseGenerator(provider=None).generate_from_requirement("User Login", acceptance_criteria="Welcome")
    assert len(offline) == 3
    assert {c.test_type for c in offline} == {"Positive", "Negative", "Boundary"}

    # OllamaAIProvider instantiation
    prov = OllamaAIProvider()
    assert prov.config.text_model == "qwen2.5:7b"


def test_app_discovery_and_exploratory_on_hms_demo() -> None:
    server = HMSDemoServer()
    base = server.start()
    settings = AppSettings()
    settings.execution.headless = True
    try:
        amap = AppDiscovery(settings).discover(f"{base}/login", max_pages=2)
        assert len(amap.pages) >= 1
        assert len(amap.pages[0].inputs) >= 2
        assert len(amap.suggested_scenarios) >= 1

        findings = ExploratoryRunner(settings).explore(f"{base}/login", max_pages=2)
        assert isinstance(findings, list)
    finally:
        server.stop()
