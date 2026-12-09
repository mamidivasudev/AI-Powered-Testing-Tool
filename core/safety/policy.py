"""Deny-by-default safety and permission engine for RecordOnce AI (Sections 21, 22)."""

from __future__ import annotations

import fnmatch
import re
from typing import Any
from urllib.parse import quote, quote_plus, urlsplit

from config.settings import ExecutionConfig
from core.models import ObservedElement, PageObservation, ToolCallRequest


_DESTRUCTIVE_KEYWORDS = re.compile(
    r"\b(delete|remove|drop|truncate|destroy|wipe|purge|erase|delete[-_ ]?all|"
    r"clean[-_ ]?up|clear[-_ ]?(all|data|records)|deactivate|terminate|uninstall|revoke)\b",
    re.IGNORECASE,
)

_SENSITIVE_SUBMIT_KEYWORDS = re.compile(
    r"\b(register|submit|save|create|update|book|confirm|upload|pay|transfer)\b",
    re.IGNORECASE,
)

# Requests that are allowed even in read-only environments (authentication / searching).
_READ_ONLY_POST_PATHS = re.compile(r"(login|signin|sign-in|log-in|auth|session|token|search|query)", re.IGNORECASE)

# Keys that submit a form / activate the focused control.
_ACTIVATION_KEYS = {"enter", "return", "numpadenter", " ", "space"}

# Every pointer action that can activate a control must obey the same destructive/submit rules.
_CLICK_LIKE_TOOLS = frozenset({"click", "double_click", "right_click"})

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class SafetyDecision:
    """Result of a safety policy evaluation.

    kind == "policy"  : a real safety/permission block (ends the run as BLOCKED).
    kind == "invalid" : the model produced something unusable (stale ref, unknown tool,
                        relative URL...). This is NOT a safety event; the model is told and retries.
    """

    def __init__(
        self,
        allowed: bool,
        reason: str = "",
        requires_approval: bool = False,
        risk_reason: str = "",
        kind: str = "policy",
    ) -> None:
        self.allowed = allowed
        self.reason = reason
        self.requires_approval = requires_approval
        self.risk_reason = risk_reason
        self.kind = kind


def _effective_port(parts) -> int | None:  # type: ignore[no-untyped-def]
    try:
        port = parts.port
    except ValueError:
        return None
    if port is not None:
        return port
    return {"http": 80, "https": 443}.get(parts.scheme)


class SafetyPolicyEngine:
    """Multi-layer safety validator for URLs, endpoints, tools, elements, and secrets."""

    def __init__(self, config: ExecutionConfig | None = None) -> None:
        self.config = config or ExecutionConfig()
        self.safety_events: list[str] = []
        # Ports of the authorised target URL(s). When set, host patterns WITHOUT an explicit
        # port only match default ports (80/443) or these pinned ports, so allowing "localhost"
        # does not open every other local service (databases, Ollama, admin consoles...).
        self.pinned_ports: set[int] = set()

    # ------------------------------------------------------------------ helpers
    def pin_target(self, url: str) -> None:
        """Remember the target URL's port so same-origin traffic stays allowed."""
        try:
            parts = urlsplit(url)
            port = _effective_port(parts)
        except ValueError:
            return
        if port is not None:
            self.pinned_ports.add(port)

    def _record_block(self, reason: str) -> SafetyDecision:
        self.safety_events.append(f"BLOCKED: {reason}")
        return SafetyDecision(allowed=False, reason=reason)

    @staticmethod
    def _invalid(reason: str) -> SafetyDecision:
        return SafetyDecision(allowed=False, reason=reason, kind="invalid")

    def _host_matches(self, hostname: str, patterns: list[str], port: int | None = None) -> bool:
        host = hostname.lower()
        for pat in patterns:
            p = pat.strip().lower()
            if not p:
                continue
            pat_host, pat_port = p, None
            if ":" in p and not p.startswith("["):
                pat_host, _, port_txt = p.rpartition(":")
                if port_txt.isdigit():
                    pat_port = int(port_txt)
                else:
                    pat_host = p
            host_ok = pat_host == host or (pat_host.startswith("*.") and fnmatch.fnmatch(host, pat_host))
            if not host_ok:
                continue
            if pat_port is not None:
                if port == pat_port:
                    return True
                continue
            # Pattern without explicit port
            if not self.pinned_ports or port is None or port in (80, 443) or port in self.pinned_ports:
                return True
        return False

    # ----------------------------------------------------------------- network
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
        try:
            parsed = urlsplit(url)
            port = _effective_port(parsed)
        except ValueError:
            return self._record_block("Malformed URL")
        if parsed.scheme not in ("http", "https"):
            if url.startswith(("about:", "data:", "blob:")):
                return SafetyDecision(allowed=True)
            return self._record_block(f"Disallowed URL scheme: {parsed.scheme or 'none'}")
        if parsed.username or parsed.password:
            return self._record_block("URLs with embedded credentials are not allowed")

        hostname = (parsed.hostname or "").lower()
        if is_navigation:
            if not self._host_matches(hostname, self.config.allowed_hosts, port):
                return self._record_block(
                    f"Unauthorized domain '{hostname}:{port}'. Allowed hosts: {sorted(self.config.allowed_hosts)}"
                )
        else:
            allowed_pool = list(self.config.allowed_hosts) + list(self.config.allowed_asset_hosts)
            if not self._host_matches(hostname, allowed_pool, port):
                return self._record_block(f"Unauthorized request domain '{hostname}:{port}'")

        upper_method = method.upper()
        if not self.config.allow_destructive and upper_method not in {
            m.upper() for m in self.config.allowed_methods
        }:
            return self._record_block(f"HTTP method '{upper_method}' is blocked by endpoint policy")

        path_lower = parsed.path.lower()
        if self.config.read_only and upper_method not in {"GET", "HEAD", "OPTIONS"}:
            if not _READ_ONLY_POST_PATHS.search(path_lower):
                return self._record_block(
                    f"Read-only environment: {upper_method} {parsed.path} is not permitted"
                )
        if not self.config.allow_destructive:
            for pattern in self.config.blocked_endpoint_patterns:
                if pattern.lower() in path_lower:
                    return self._record_block(
                        f"Destructive endpoint path blocked ({parsed.path} matches '{pattern}')"
                    )
        return SafetyDecision(allowed=True)

    # ---------------------------------------------------------------- elements
    def _find_element(self, ref: str | None, obs: PageObservation) -> ObservedElement | None:
        if not ref:
            return None
        for el in obs.elements:
            if el.ref == ref:
                return el
        return None

    def _matches_blocked_endpoint(self, value: str) -> bool:
        low = (value or "").lower()
        return bool(low) and any(pat.lower() in low for pat in self.config.blocked_endpoint_patterns)

    def _is_destructive_element(self, el: ObservedElement) -> str | None:
        if el.attributes.get("data-action", "").lower() == "destructive":
            return f"Element '{el.ref}' is marked as destructive (data-action=destructive)"
        for key in ("href", "form-action", "formaction"):
            val = el.attributes.get(key, "")
            if self._matches_blocked_endpoint(val):
                return f"Element '{el.ref}' targets a destructive endpoint ({val})"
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

    def _sensitive_reason(self, el: ObservedElement) -> str | None:
        """State-changing submit/action heuristic (independent of the approval flag)."""
        btn_type = el.attributes.get("type", "").lower()
        if btn_type == "button":
            return None
        label = f"{el.text} {el.accessible_name} {el.attributes.get('id', '')}".strip()
        if btn_type == "submit" or _SENSITIVE_SUBMIT_KEYWORDS.search(label):
            low = label.lower()
            if "login" in low or "log in" in low or "sign in" in low or "search" in low:
                return None
            return f"State-changing form/action submission on '{label[:50] or el.ref}'"
        return None

    def _is_sensitive_action(self, el: ObservedElement) -> str | None:
        if not self.config.require_approval_for_sensitive:
            return None
        return self._sensitive_reason(el)

    # ------------------------------------------------------------- tool calls
    def validate_tool_call(
        self, request: ToolCallRequest, observation: PageObservation
    ) -> SafetyDecision:
        """Validate an AI tool call against safety policies before execution."""
        tool = request.tool_name
        args = request.arguments

        if tool == "navigate":
            url = str(args.get("url", ""))
            return self.validate_url(url)

        if tool in _CLICK_LIKE_TOOLS or tool in ("hover", "check", "uncheck"):
            ref = args.get("element_ref")
            el = self._find_element(ref, observation)
            if el is None:
                return self._invalid(f"Unknown or stale element_ref '{ref}'. Use a ref from the current observation.")
            if not self.config.allow_destructive:
                if reason := self._is_destructive_element(el):
                    return self._record_block(reason)
            if tool in _CLICK_LIKE_TOOLS:
                if not self.config.allow_form_submit and el.attributes.get("type", "").lower() == "submit":
                    return self._record_block("Form submission is disabled by safety policy")
                if self.config.read_only and (risk := self._sensitive_reason(el)):
                    return self._record_block(f"Read-only environment: {risk}")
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
                return self._invalid(f"Unknown or stale element_ref '{ref}'. Use a ref from the current observation.")
            if el.input_type == "password" and not self.config.allow_login:
                return self._record_block("Login/password entry is disabled by safety policy")

        return SafetyDecision(allowed=True)

    def validate_key_press(self, key: str, focused: dict[str, Any] | None) -> SafetyDecision:
        """Keyboard activation (Enter/Space) must obey the same rules as clicking.

        `focused` describes document.activeElement: tag, type, text, id, name, data-action,
        href, form_action, in_form, submit_label.
        """
        if key.strip().lower() not in _ACTIVATION_KEYS or not focused:
            return SafetyDecision(allowed=True)

        tag = str(focused.get("tag", "")).lower()
        ftype = str(focused.get("type", "")).lower()
        in_form = bool(focused.get("in_form"))
        activates = tag in ("button", "a", "summary") or ftype in ("submit", "button", "checkbox", "radio") or (
            in_form and tag in ("input", "select") and key.strip().lower() in {"enter", "return", "numpadenter"}
        )
        if not activates:
            return SafetyDecision(allowed=True)

        attrs: dict[str, str] = {
            "id": str(focused.get("id", "")),
            "name": str(focused.get("name", "")),
            "data-action": str(focused.get("data_action", "")),
            "data-testid": str(focused.get("testid", "")),
            "href": str(focused.get("href", "")),
            "form-action": str(focused.get("form_action", "")),
            "type": "submit" if (in_form and tag in ("input", "select")) else ftype,
        }
        label = str(focused.get("submit_label", "") or focused.get("text", ""))
        el = ObservedElement(
            ref="(focused)",
            tag=tag,
            text=label,
            accessible_name=label,
            attributes=attrs,
        )
        if not self.config.allow_destructive and (reason := self._is_destructive_element(el)):
            return self._record_block(f"Key '{key}' would activate a destructive control: {reason}")
        if in_form or ftype == "submit":
            if not self.config.allow_form_submit:
                return self._record_block("Form submission by keyboard is disabled by safety policy")
            risk = self._sensitive_reason(el)
            if risk and self.config.read_only:
                return self._record_block(f"Read-only environment: {risk}")
            if risk and self.config.require_approval_for_sensitive:
                return SafetyDecision(allowed=True, requires_approval=True, risk_reason=risk)
        return SafetyDecision(allowed=True)

    # ----------------------------------------------------------------- secrets
    @staticmethod
    def mask_secrets(value: Any, secrets: dict[str, str]) -> Any:
        """Recursively mask secret values in strings, dicts, and lists.

        Longest secrets are masked first so a short secret (e.g. username "demo") cannot
        break up a longer one (password "demo123") and leave a readable fragment.
        """
        secret_vals = sorted(
            {form for v in secrets.values() if v for form in (v, quote(v, safe=""), quote_plus(v))},
            key=len,
            reverse=True,
        )
        if isinstance(value, str):
            masked = value
            for sv in secret_vals:
                if sv in masked:
                    masked = masked.replace(sv, "***")
            return masked
        if isinstance(value, dict):
            return {
                k: ("***" if "password" in str(k).lower() and v else SafetyPolicyEngine.mask_secrets(v, secrets))
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [SafetyPolicyEngine.mask_secrets(item, secrets) for item in value]
        return value
