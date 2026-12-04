"""Pydantic-validated controlled tool registry (Section 16)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urljoin
from pydantic import BaseModel, Field, ValidationError

from core.approvals.manager import ApprovalManager
from core.assertions.engine import AssertionEngine
from core.browser.engine import BrowserEngine
from core.models import (
    ApprovalDecision,
    AssertionSpec,
    AssertionType,
    ObservedElement,
    PageObservation,
    ToolCallRequest,
    ToolExecutionResult,
)
from core.safety.policy import SafetyPolicyEngine


class InspectPageArgs(BaseModel):
    pass


class NavigateArgs(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class ElementRefArgs(BaseModel):
    element_ref: str = Field(min_length=1, max_length=32)


class FillArgs(BaseModel):
    element_ref: str = Field(min_length=1, max_length=32)
    value: str = Field(max_length=1000)


class SelectOptionArgs(BaseModel):
    element_ref: str = Field(min_length=1, max_length=32)
    value: str = Field(min_length=1, max_length=200)


class PressKeyArgs(BaseModel):
    key: str = Field(min_length=1, max_length=40)


class ScrollArgs(BaseModel):
    direction: Literal["up", "down"] = "down"
    amount: int = Field(default=400, ge=50, le=5000)


class WaitForTextArgs(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    timeout_ms: int = Field(default=5000, ge=100, le=30000)


class VerifyTextArgs(BaseModel):
    expected_text: str = Field(min_length=1, max_length=500)
    element_ref: str | None = None
    exact: bool = False


class VerifyElementArgs(BaseModel):
    element_ref: str = Field(min_length=1, max_length=32)
    state: Literal["visible", "exists", "absent", "enabled", "disabled"] = "visible"


class VerifyUrlArgs(BaseModel):
    expected_url: str = Field(min_length=1, max_length=2048)


class SwitchTabArgs(BaseModel):
    index: int = Field(ge=0, le=50)


class SwitchFrameArgs(BaseModel):
    target: str = Field(default="main", max_length=200)


class VerifyTableArgs(BaseModel):
    element_ref: str = Field(min_length=1, max_length=32)
    expected_text: str = Field(min_length=1, max_length=500)


class FinishTestArgs(BaseModel):
    summary: str = ""


class StopTestArgs(BaseModel):
    reason: str = ""


TOOL_SCHEMAS: dict[str, type[BaseModel]] = {
    "inspect_page": InspectPageArgs,
    "navigate": NavigateArgs,
    "back": InspectPageArgs,
    "forward": InspectPageArgs,
    "refresh": InspectPageArgs,
    "switch_tab": SwitchTabArgs,
    "switch_frame": SwitchFrameArgs,
    "click": ElementRefArgs,
    "fill": FillArgs,
    "clear_input": ElementRefArgs,
    "select_option": SelectOptionArgs,
    "check": ElementRefArgs,
    "uncheck": ElementRefArgs,
    "press_key": PressKeyArgs,
    "scroll": ScrollArgs,
    "hover": ElementRefArgs,
    "read_text": ElementRefArgs,
    "read_table": ElementRefArgs,
    "wait_for_element": ElementRefArgs,
    "wait_for_text": WaitForTextArgs,
    "take_screenshot": InspectPageArgs,
    "verify_text": VerifyTextArgs,
    "verify_element": VerifyElementArgs,
    "verify_url": VerifyUrlArgs,
    "verify_table": VerifyTableArgs,
    "finish_test": FinishTestArgs,
    "stop_test": StopTestArgs,
}


def tool_call_json_schema() -> dict[str, Any]:
    """JSON schema for Ollama structured output: forces a known tool name and an object of arguments."""
    return {
        "type": "object",
        "properties": {
            "tool_name": {"type": "string", "enum": sorted(TOOL_SCHEMAS.keys())},
            "arguments": {"type": "object"},
            "reasoning": {"type": "string"},
        },
        "required": ["tool_name", "arguments"],
    }


class ToolRegistry:
    """Validates AI tool calls with Pydantic + SafetyPolicyEngine and executes them."""

    def __init__(self) -> None:
        self._assertions = AssertionEngine()

    @staticmethod
    def describe_tools() -> list[dict[str, str]]:
        """Concise tool descriptions for the AI system prompt."""
        return [
            {"name": "inspect_page", "args": "{}", "desc": "Refresh page observation"},
            {"name": "navigate", "args": '{"url": "..."}', "desc": "Navigate to an authorized URL"},
            {"name": "back", "args": "{}", "desc": "Go back to previous page"},
            {"name": "forward", "args": "{}", "desc": "Go forward in browser history"},
            {"name": "refresh", "args": "{}", "desc": "Reload current page"},
            {"name": "switch_tab", "args": '{"index": 0}', "desc": "Switch to another open browser tab"},
            {"name": "switch_frame", "args": '{"target": "main"}', "desc": "Switch into iframe by name/selector or 'main'"},
            {"name": "read_table", "args": '{"element_ref": "e1"}', "desc": "Read structured headers and rows from a table"},
            {"name": "verify_table", "args": '{"element_ref": "e1", "expected_text": "..."}', "desc": "Verify text exists in a table"},
            {"name": "click", "args": '{"element_ref": "e1"}', "desc": "Click a visible enabled element"},
            {"name": "fill", "args": '{"element_ref": "e1", "value": "..."}', "desc": "Fill input/textarea (supports {{TEST_USERNAME}} / {{TEST_PASSWORD}})"},
            {"name": "clear_input", "args": '{"element_ref": "e1"}', "desc": "Clear an input field"},
            {"name": "select_option", "args": '{"element_ref": "e1", "value": "..."}', "desc": "Select dropdown option"},
            {"name": "check", "args": '{"element_ref": "e1"}', "desc": "Check checkbox/radio"},
            {"name": "uncheck", "args": '{"element_ref": "e1"}', "desc": "Uncheck checkbox"},
            {"name": "press_key", "args": '{"key": "Enter"}', "desc": "Press a keyboard key"},
            {"name": "scroll", "args": '{"direction": "down", "amount": 400}', "desc": "Scroll the page"},
            {"name": "hover", "args": '{"element_ref": "e1"}', "desc": "Hover over element"},
            {"name": "read_text", "args": '{"element_ref": "e1"}', "desc": "Read text of element"},
            {"name": "wait_for_element", "args": '{"element_ref": "e1"}', "desc": "Wait for element visibility"},
            {"name": "wait_for_text", "args": '{"text": "...", "timeout_ms": 5000}', "desc": "Wait for text to appear"},
            {"name": "take_screenshot", "args": "{}", "desc": "Capture a screenshot"},
            {"name": "verify_text", "args": '{"expected_text": "...", "element_ref": "e1", "exact": false}', "desc": "Deterministically verify visible text"},
            {"name": "verify_element", "args": '{"element_ref": "e1", "state": "visible"}', "desc": "Deterministically verify element state"},
            {"name": "verify_url", "args": '{"expected_url": "..."}', "desc": "Deterministically verify current URL"},
            {"name": "finish_test", "args": '{"summary": "..."}', "desc": "Request test completion after verifying goals"},
            {"name": "stop_test", "args": '{"reason": "..."}', "desc": "Stop test when blocked or impossible"},
        ]

    @staticmethod
    def _find_element(ref: str, obs: PageObservation) -> ObservedElement | None:
        for el in obs.elements:
            if el.ref == ref:
                return el
        return None

    @staticmethod
    def _resolve_locator(el: ObservedElement, browser: BrowserEngine) -> str:
        for cand in el.candidate_locators:
            try:
                if browser.active_target.locator(cand).count() == 1:
                    return cand
            except Exception:  # noqa: BLE001
                continue
        if el.candidate_locators:
            return el.candidate_locators[0]
        raise ValueError(f"No valid locator for element {el.ref}")

    @staticmethod
    def _resolve_secret(value: str, secrets: dict[str, str]) -> str:
        resolved = value
        for k, v in secrets.items():
            resolved = resolved.replace(f"{{{{{k}}}}}", v)
            if resolved == k:
                resolved = v
        return resolved

    def execute(
        self,
        request: ToolCallRequest,
        browser: BrowserEngine,
        observation: PageObservation,
        safety: SafetyPolicyEngine,
        secrets: dict[str, str] | None = None,
        screenshot_dir: Path | None = None,
        approvals: ApprovalManager | None = None,
    ) -> ToolExecutionResult:
        started = time.monotonic()
        secrets = secrets or {}
        tool = request.tool_name

        schema = TOOL_SCHEMAS.get(tool)
        if schema is None:
            # Not a safety event: the model produced an unusable tool name. Tell it and let it retry.
            return ToolExecutionResult(
                tool_name=tool,
                success=False,
                blocked=False,
                message=f"Unknown tool '{tool}'. Valid tools: {', '.join(sorted(TOOL_SCHEMAS))}",
            )

        try:
            args = schema(**request.arguments)
        except ValidationError as exc:
            first_err = exc.errors()[0]
            field = ".".join(str(x) for x in first_err.get("loc", [])) or "arguments"
            return ToolExecutionResult(
                tool_name=tool,
                success=False,
                message=f"Invalid tool arguments for '{tool}' ({field}: {first_err['msg']}). Expected: {schema.model_json_schema().get('properties', {}).keys()}",
            )

        # Relative navigation ("/dashboard") is resolved against the current page, then policy-checked.
        if tool == "navigate" and isinstance(args, NavigateArgs):
            resolved_url = urljoin(observation.url or "", args.url)
            if resolved_url != args.url:
                args = NavigateArgs(url=resolved_url)
                request = ToolCallRequest(
                    tool_name=tool, arguments={"url": resolved_url}, reasoning=request.reasoning
                )

        decision = safety.validate_tool_call(request, observation)
        if not decision.allowed:
            if decision.kind == "invalid":
                return ToolExecutionResult(
                    tool_name=tool, success=False, blocked=False, message=f"Invalid tool call: {decision.reason}"
                )
            return ToolExecutionResult(
                tool_name=tool,
                success=False,
                blocked=True,
                message=f"BLOCKED by safety policy: {decision.reason}",
            )

        if tool == "press_key" and isinstance(args, PressKeyArgs):
            key_decision = safety.validate_key_press(args.key, browser.focused_element_info())
            if not key_decision.allowed:
                return ToolExecutionResult(
                    tool_name=tool,
                    success=False,
                    blocked=True,
                    message=f"BLOCKED by safety policy: {key_decision.reason}",
                )
            if key_decision.requires_approval:
                decision = key_decision

        if decision.requires_approval:
            mgr = approvals or ApprovalManager()
            approval = mgr.request_approval(
                proposed_action=f"{tool} {request.arguments}",
                target_application=observation.url,
                target_element_or_endpoint=str(request.arguments.get("element_ref", observation.url)),
                expected_effect=request.reasoning or "Perform state-changing action",
                reason_for_action=request.reasoning or "Requested by AI test plan",
                potential_risk=decision.risk_reason or "Modifies application state",
            )
            if approval == ApprovalDecision.REJECT:
                return ToolExecutionResult(
                    tool_name=tool,
                    success=False,
                    blocked=True,
                    message=f"REJECTED by human reviewer: {decision.risk_reason}",
                )
            if approval == ApprovalDecision.STOP:
                return ToolExecutionResult(
                    tool_name=tool,
                    success=False,
                    blocked=True,
                    data={"stop_requested": True},
                    message=f"STOPPED by human reviewer: {decision.risk_reason}",
                )

        try:
            if tool == "inspect_page":
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message="Page inspection requested",
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "navigate":
                assert isinstance(args, NavigateArgs)
                new_url = browser.navigate(args.url)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message=f"Navigated to {new_url}",
                    data={"url": new_url},
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "back":
                new_url = browser.back()
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Navigated back to {new_url}", duration_ms=(time.monotonic() - started) * 1000)

            if tool == "forward":
                new_url = browser.forward()
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Navigated forward to {new_url}", duration_ms=(time.monotonic() - started) * 1000)

            if tool == "refresh":
                new_url = browser.refresh()
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Refreshed {new_url}", duration_ms=(time.monotonic() - started) * 1000)

            if tool == "switch_tab":
                assert isinstance(args, SwitchTabArgs)
                new_url = browser.switch_tab(args.index)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Switched to tab {args.index} ({new_url})", duration_ms=(time.monotonic() - started) * 1000)

            if tool == "switch_frame":
                assert isinstance(args, SwitchFrameArgs)
                frame_name = browser.switch_frame(args.target)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Switched frame to '{frame_name}'", duration_ms=(time.monotonic() - started) * 1000)

            if tool == "press_key":
                assert isinstance(args, PressKeyArgs)
                browser.press_key(args.key)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message=f"Pressed key {args.key}",
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "scroll":
                assert isinstance(args, ScrollArgs)
                browser.scroll(args.direction, args.amount)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message=f"Scrolled {args.direction} by {args.amount}px",
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "wait_for_text":
                assert isinstance(args, WaitForTextArgs)
                browser.wait_for_text(args.text, args.timeout_ms)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message=f"Text appeared: '{args.text}'",
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "take_screenshot":
                out_dir = screenshot_dir or Path("storage/screenshots")
                file_path = out_dir / f"shot_{int(time.time() * 1000)}.png"
                saved = browser.screenshot(file_path)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message=f"Saved screenshot to {saved}" if saved else "Screenshot failed (page unavailable)",
                    data={"screenshot": saved} if saved else {},
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "verify_text":
                assert isinstance(args, VerifyTextArgs)
                locator_str = None
                if args.element_ref:
                    el = self._find_element(args.element_ref, observation)
                    if el is None:
                        return ToolExecutionResult(
                            tool_name=tool,
                            success=False,
                            message=f"Element ref '{args.element_ref}' not found",
                        )
                    locator_str = self._resolve_locator(el, browser)
                spec = AssertionSpec(
                    assertion_id=f"ai_verify_text_{int(time.time() * 1000)}",
                    assertion_type=AssertionType.TEXT_EXACT if args.exact else AssertionType.TEXT_CONTAINS,
                    target_ref=args.element_ref,
                    target_locator=locator_str,
                    expected_value=args.expected_text,
                )
                outcome = self._assertions.evaluate(spec, browser, observation)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=outcome.passed,
                    message=f"verify_text {'PASSED' if outcome.passed else 'FAILED'}: {outcome.evidence}",
                    data={"assertion_outcome": outcome.model_dump()},
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "verify_element":
                assert isinstance(args, VerifyElementArgs)
                el = self._find_element(args.element_ref, observation)
                if el is None:
                    return ToolExecutionResult(
                        tool_name=tool,
                        success=False,
                        message=f"Element ref '{args.element_ref}' not found",
                    )
                locator_str = self._resolve_locator(el, browser)
                state_map = {
                    "visible": AssertionType.ELEMENT_VISIBLE,
                    "exists": AssertionType.ELEMENT_EXISTS,
                    "absent": AssertionType.ELEMENT_ABSENT,
                    "enabled": AssertionType.ELEMENT_ENABLED,
                    "disabled": AssertionType.ELEMENT_DISABLED,
                }
                spec = AssertionSpec(
                    assertion_id=f"ai_verify_el_{int(time.time() * 1000)}",
                    assertion_type=state_map[args.state],
                    target_ref=args.element_ref,
                    target_locator=locator_str,
                    expected_value=args.state,
                )
                outcome = self._assertions.evaluate(spec, browser, observation)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=outcome.passed,
                    message=f"verify_element {'PASSED' if outcome.passed else 'FAILED'}: {outcome.evidence}",
                    data={"assertion_outcome": outcome.model_dump()},
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool == "verify_url":
                assert isinstance(args, VerifyUrlArgs)
                spec = AssertionSpec(
                    assertion_id=f"ai_verify_url_{int(time.time() * 1000)}",
                    assertion_type=AssertionType.URL_MATCH,
                    expected_value=args.expected_url,
                )
                outcome = self._assertions.evaluate(spec, browser, observation)
                return ToolExecutionResult(
                    tool_name=tool,
                    success=outcome.passed,
                    message=f"verify_url {'PASSED' if outcome.passed else 'FAILED'}: {outcome.evidence}",
                    data={"assertion_outcome": outcome.model_dump()},
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            if tool in ("finish_test", "stop_test"):
                return ToolExecutionResult(
                    tool_name=tool,
                    success=True,
                    message=getattr(args, "summary", "") or getattr(args, "reason", "") or tool,
                    duration_ms=(time.monotonic() - started) * 1000,
                )

            # Element-targeted interaction tools
            el_ref = getattr(args, "element_ref")
            el = self._find_element(el_ref, observation)
            if el is None:
                return ToolExecutionResult(
                    tool_name=tool,
                    success=False,
                    message=f"Element ref '{el_ref}' not found in current observation",
                )
            locator_str = self._resolve_locator(el, browser)

            if tool == "click":
                browser.click(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Clicked {el_ref} ({locator_str})", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "fill":
                assert isinstance(args, FillArgs)
                real_val = self._resolve_secret(args.value, secrets)
                browser.fill(locator_str, real_val)
                display_val = "***" if el.input_type == "password" or real_val != args.value else args.value
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Filled {el_ref} with '{display_val}'", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "clear_input":
                browser.clear_input(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Cleared {el_ref}", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "select_option":
                assert isinstance(args, SelectOptionArgs)
                browser.select_option(locator_str, args.value)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Selected '{args.value}' in {el_ref}", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "check":
                browser.check(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Checked {el_ref}", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "uncheck":
                browser.uncheck(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Unchecked {el_ref}", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "hover":
                browser.hover(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Hovered {el_ref}", duration_ms=(time.monotonic() - started) * 1000)
            if tool == "read_text":
                txt = browser.read_text(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Read text from {el_ref}", data={"text": txt}, duration_ms=(time.monotonic() - started) * 1000)
            if tool == "read_table":
                table_data = browser.read_table(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Read table {el_ref} ({len(table_data.get('rows', []))} rows)", data={"table": table_data}, duration_ms=(time.monotonic() - started) * 1000)
            if tool == "verify_table":
                assert isinstance(args, VerifyTableArgs)
                table_data = browser.read_table(locator_str)
                flat = " ".join(" ".join(r) for r in table_data.get("rows", []))
                passed = args.expected_text in flat
                return ToolExecutionResult(
                    tool_name=tool,
                    success=passed,
                    message=f"verify_table {'PASSED' if passed else 'FAILED'}: '{args.expected_text}' in {el_ref}",
                    data={"table": table_data},
                    duration_ms=(time.monotonic() - started) * 1000,
                )
            if tool == "wait_for_element":
                browser.wait_for_element(locator_str)
                return ToolExecutionResult(tool_name=tool, success=True, message=f"Element {el_ref} is visible", duration_ms=(time.monotonic() - started) * 1000)

            return ToolExecutionResult(tool_name=tool, success=False, message=f"Unhandled tool: {tool}")
        except Exception as exc:  # noqa: BLE001
            return ToolExecutionResult(
                tool_name=tool,
                success=False,
                message=f"Tool '{tool}' failed: {exc}",
                duration_ms=(time.monotonic() - started) * 1000,
            )
