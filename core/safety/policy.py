"""Deny-by-default safety and permission engine for RecordOnce AI (Sections 21, 22)."""

from __future__ import annotations

import fnmatch
import re
from typing import Any
from urllib.parse import urlsplit

from config.settings import ExecutionConfig
from core.models import ObservedElement, PageObservation, ToolCallRequest


_DESTRUCTIVE_KEYWORDS = re.compile(
    r"\b(delete|remove|drop|truncate|destroy|wipe|purge|erase|delete[-_ ]?all)\b",
    re.IGNORECASE,
)

_SENSITIVE_SUBMIT_KEYWORDS = re.compile(
    r"\b(register|submit|save|create|update|book|confirm|upload|pay|transfer)\b",
    re.IGNORECASE,
)


class SafetyDecision:
    """Result of a safety policy evaluation."""

    def __init__(
        self,
        allowed: bool,
        reason: str = "",
        requires_approval: bool = False,
        risk_reason: str = "",
    ) -> None:
        self.allowed = allowed
        self.reason = reason
        self.requires_approval = requires_approval
        self.risk_reason = risk_reason


class SafetyPolicyEngine:
    """Multi-layer safety validator for URLs, endpoints, tools, elements, and secrets."""

    def __init__(self, config: ExecutionConfig | None = None) -> None:
        self.config = config or ExecutionConfig()
        self.safety_events: list[str] = []

    def _record_block(self, reason: str) -> SafetyDecision:
        self.safety_events.append(f"BLOCKED: {reason}")
        return SafetyDecision(allowed=False, reason=reason)

    @staticmethod
    def _host_matches(hostname: str, patterns: list[str]) -> bool:
        host = hostname.lower()
        for pat in patterns:
            p = pat.strip().lower()
            if not p:
                continue
            if p == host or (p.startswith("*.") and fnmatch.fnmatch(host, p)):
                return True
        return False

    def validate_url(self, url: str) -> SafetyDecision:
        """Validate a navigation URL against scheme, credentials, host allowlist, and blocked paths."""
        return self.validate_network_request(url=url, method="GET", is_navigation=True)

    def validate_network_request(
        self,
        url: str,
        method: str = "GET",
        is_navigation: bool = True,
    ) -> SafetyDecision:
        """Validate HTTP(S) navigation or subresource/API requests against domain & endpoint policies."""
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            if url.startswith(("about:", "data:", "blob:")):
                return SafetyDecision(allowed=True)
            return self._record_block(f"Disallowed URL scheme: {parsed.scheme or 'none'}")
        if parsed.username or parsed.password:
            return self._record_block("URLs with embedded credentials are not allowed")

        hostname = (parsed.hostname or "").lower()
        if is_navigation:
            if not self._host_matches(hostname, self.config.allowed_hosts):
                return self._record_block(
                    f"Unauthorized domain '{hostname}'. Allowed hosts: {sorted(self.config.allowed_hosts)}"
                )
        else:
            allowed_pool = list(self.config.allowed_hosts) + list(self.config.allowed_asset_hosts)
            if not self._host_matches(hostname, allowed_pool):
                return self._record_block(
                    f"Unauthorized request domain '{hostname}'"
                )

        upper_method = method.upper()
        if not self.config.allow_destructive and upper_method not in {
            m.upper() for m in self.config.allowed_methods
        }:
            return self._record_block(f"HTTP method '{upper_method}' is blocked by endpoint policy")

        path_lower = parsed.path.lower()
        if not self.config.allow_destructive:
            for pattern in self.config.blocked_endpoint_patterns:
                if pattern.lower() in path_lower:
                    return self._record_block(
                        f"Destructive endpoint path blocked ({parsed.path} matches '{pattern}')"
                    )
        return SafetyDecision(allowed=True)

    def _find_element(self, ref: str | None, obs: PageObservation) -> ObservedElement | None:
        if not ref:
            return None
        for el in obs.elements:
            if el.ref == ref:
                return el
        return None

    def _is_destructive_element(self, el: ObservedElement) -> str | None:
        if el.attributes.get("data-action", "").lower() == "destructive":
            return f"Element '{el.ref}' is marked as destructive (data-action=destructive)"
        href = el.attributes.get("href", "")
        if any(pat.lower() in href.lower() for pat in self.config.blocked_endpoint_patterns):
            return f"Element '{el.ref}' targets a destructive endpoint ({href})"
        fields = [
            el.text,
            el.accessible_name,
            el.attributes.get("id", ""),
            el.attributes.get("data-testid", ""),
            el.attributes.get("name", ""),
        ]
        for field in fields:
            if field and _DESTRUCTIVE_KEYWORDS.search(field):
                return f"Element '{el.ref}' matches destructive pattern ('{field[:40]}')"
        return None

    def _is_sensitive_action(self, el: ObservedElement) -> str | None:
        if not self.config.require_approval_for_sensitive:
            return None
        btn_type = el.attributes.get("type", "").lower()
        if btn_type == "button":
            return None
        label = f"{el.text} {el.accessible_name} {el.attributes.get('id', '')}".strip()
        if btn_type == "submit" or _SENSITIVE_SUBMIT_KEYWORDS.search(label):
            if "login" in label.lower() or "search" in label.lower():
                return None
            return f"State-changing form/action submission on '{label[:50] or el.ref}'"
        return None

    def validate_tool_call(
        self, request: ToolCallRequest, observation: PageObservation
    ) -> SafetyDecision:
        """Validate an AI tool call against safety policies before execution."""
        tool = request.tool_name
        args = request.arguments

        if tool == "navigate":
            url = str(args.get("url", ""))
            return self.validate_url(url)

        if tool in ("click", "hover", "check", "uncheck"):
            ref = args.get("element_ref")
            el = self._find_element(ref, observation)
            if el is None:
                return self._record_block(f"Unknown or stale element_ref '{ref}'")
            if not self.config.allow_destructive:
                if reason := self._is_destructive_element(el):
                    return self._record_block(reason)
            if tool == "click":
                if not self.config.allow_form_submit and el.attributes.get("type", "").lower() == "submit":
                    return self._record_block("Form submission is disabled by safety policy")
                if risk := self._is_sensitive_action(el):
                    return SafetyDecision(
                        allowed=True,
                        requires_approval=True,
                        risk_reason=risk,
                    )

        if tool in ("fill", "clear_input", "select_option"):
            ref = args.get("element_ref")
            el = self._find_element(ref, observation)
            if el is None:
                return self._record_block(f"Unknown or stale element_ref '{ref}'")
            if el.input_type == "password" and not self.config.allow_login:
                return self._record_block("Login/password entry is disabled by safety policy")

        return SafetyDecision(allowed=True)

    @staticmethod
    def mask_secrets(value: Any, secrets: dict[str, str]) -> Any:
        """Recursively mask secret values in strings, dicts, and lists."""
        secret_vals = [v for v in secrets.values() if v]
        if isinstance(value, str):
            masked = value
            for sv in secret_vals:
                if sv in masked:
                    masked = masked.replace(sv, "***")
            return masked
        if isinstance(value, dict):
            return {
                k: ("***" if "password" in k.lower() and v else SafetyPolicyEngine.mask_secrets(v, secrets))
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [SafetyPolicyEngine.mask_secrets(item, secrets) for item in value]
        return value
