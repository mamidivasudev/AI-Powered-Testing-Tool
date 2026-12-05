"""Optional external issue tracker adapters (GitHub Issues, Jira) — Milestone 8."""

from __future__ import annotations

from typing import Any, Protocol
import httpx


class IssueTrackerAdapter(Protocol):
    """Optional external tracker interface; RecordOnce AI works independently without it."""

    def create_issue(self, title: str, body: str, labels: list[str] | None = None) -> dict[str, Any]: ...


class GitHubIssuesAdapter:
    """Optional GitHub Issues REST adapter (token supplied at runtime, never hardcoded)."""

    def __init__(self, repo: str, token: str, api_base: str = "https://api.github.com") -> None:
        self.repo = repo
        self.token = token
        self.api_base = api_base.rstrip("/")

    def create_issue(self, title: str, body: str, labels: list[str] | None = None) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            r = client.post(
                f"{self.api_base}/repos/{self.repo}/issues",
                headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"},
                json={"title": title, "body": body, "labels": labels or ["bug"]},
            )
            r.raise_for_status()
            return dict(r.json())


class JiraAdapter:
    """Optional Jira Cloud REST v3 adapter (credentials supplied at runtime)."""

    def __init__(self, base_url: str, email: str, api_token: str, project_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.api_token = api_token
        self.project_key = project_key

    def create_issue(self, title: str, body: str, labels: list[str] | None = None) -> dict[str, Any]:
        with httpx.Client(timeout=15.0) as client:
            r = client.post(
                f"{self.base_url}/rest/api/3/issue",
                auth=(self.email, self.api_token),
                json={
                    "fields": {
                        "project": {"key": self.project_key},
                        "summary": title,
                        "issuetype": {"name": "Bug"},
                        "labels": labels or [],
                    }
                },
            )
            r.raise_for_status()
            return dict(r.json())
