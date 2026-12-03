"""AI failure analysis distinguishing confirmed facts from AI hypotheses (Section 28)."""

from __future__ import annotations

import json
from pydantic import BaseModel, Field

from ai.ollama.client import OllamaClient, OllamaError
from core.models import ExecutionReport


class FailureAnalysis(BaseModel):
    """Structured root-cause analysis for failed/incomplete test runs."""

    failure_summary: str
    likely_category: str  # locator_issue | application_defect | test_data_issue | network_issue | safety_block
    confirmed_facts: list[str] = Field(default_factory=list)
    ai_hypotheses: list[str] = Field(default_factory=list)
    troubleshooting_steps: list[str] = Field(default_factory=list)


class FailureAnalyzer:
    """Analyzes ExecutionReport evidence with deterministic facts + optional Ollama reasoning."""

    def __init__(self, ollama: OllamaClient | None = None) -> None:
        self.ollama = ollama or OllamaClient()

    @staticmethod
    def _collect_confirmed_facts(report: ExecutionReport) -> list[str]:
        facts = [
            f"Final status: {report.status.value}",
            f"Target URL: {report.url}",
            f"Total actions executed: {report.total_actions}",
        ]
        if report.summary:
            facts.append(f"Summary: {report.summary}")
        for a in report.assertions:
            if not a.passed:
                facts.append(f"Failed assertion {a.assertion_id}: expected '{a.expected_value}', actual '{a.actual_value[:120]}'")
        if report.console_errors:
            facts.append(f"Console errors observed ({len(report.console_errors)}): {report.console_errors[0]}")
        if report.failed_requests:
            facts.append(f"Failed network requests ({len(report.failed_requests)}): {report.failed_requests[0]}")
        if report.safety_events:
            facts.append(f"Safety blocks ({len(report.safety_events)}): {report.safety_events[0]}")
        return facts

    def analyze(self, report: ExecutionReport, use_ai: bool = True) -> FailureAnalysis:
        facts = self._collect_confirmed_facts(report)
        default_cat = "network_issue" if report.failed_requests else ("safety_block" if report.safety_events else "application_defect")

        if not use_ai:
            return FailureAnalysis(
                failure_summary=report.summary or f"Execution ended with {report.status.value}",
                likely_category=default_cat,
                confirmed_facts=facts,
                ai_hypotheses=["AI analysis skipped (offline/deterministic mode)."],
                troubleshooting_steps=["Review failed assertions, console errors, and screenshots."],
            )

        prompt = {
            "objective": report.objective,
            "status": report.status.value,
            "confirmed_facts": facts,
            "steps": [s.model_dump() for s in report.steps[-8:]],
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a senior QA Failure Analyst. Return JSON with keys: "
                    '"failure_summary", "likely_category" (one of locator_issue, application_defect, test_data_issue, network_issue, safety_block), '
                    '"ai_hypotheses" (list of strings), "troubleshooting_steps" (list of strings). '
                    "Do not invent facts not in confirmed_facts."
                ),
            },
            {"role": "user", "content": json.dumps(prompt)},
        ]
        try:
            raw = self.ollama.chat_json(messages)
            return FailureAnalysis(
                failure_summary=str(raw.get("failure_summary") or report.summary),
                likely_category=str(raw.get("likely_category") or default_cat),
                confirmed_facts=facts,
                ai_hypotheses=[str(x) for x in raw.get("ai_hypotheses", [])],
                troubleshooting_steps=[str(x) for x in raw.get("troubleshooting_steps", [])],
            )
        except OllamaError:
            return FailureAnalysis(
                failure_summary=report.summary or f"Execution ended with {report.status.value}",
                likely_category=default_cat,
                confirmed_facts=facts,
                ai_hypotheses=["Ollama was unavailable during post-failure analysis."],
                troubleshooting_steps=["Inspect captured screenshot and failed network/console logs."],
            )
