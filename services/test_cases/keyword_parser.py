"""Keyword-driven, BDD (Given/When/Then), and CSV/Excel/JSON test case parser (Milestone 2)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from core.models import AssertionSpec, AssertionType, RecordedLocator, RecordedStep, Recording
from core.planner.planner import _spec_from_expected

KEYWORD_MAP: dict[str, str] = {
    "OPEN_URL": "navigate",
    "NAVIGATE": "navigate",
    "CLICK": "click",
    "DOUBLE_CLICK": "double_click",
    "RIGHT_CLICK": "right_click",
    "FILL": "fill",
    "TYPE": "fill",
    "CLEAR": "clear_input",
    "SELECT_OPTION": "select_option",
    "CHECK": "check",
    "UNCHECK": "uncheck",
    "PRESS_KEY": "press_key",
    "HOVER": "hover",
    "SCROLL": "scroll",
    "WAIT_FOR_ELEMENT": "wait_for_element",
    "WAIT_FOR_TEXT": "wait_for_text",
    "WAIT_FOR_URL": "wait_for_url",
    "SWITCH_TAB": "switch_tab",
    "SWITCH_FRAME": "switch_frame",
    "TAKE_SCREENSHOT": "take_screenshot",
    "EXTRACT_VALUE": "extract_value",
    "SET_VARIABLE": "set_variable",
}


def parse_keyword_script(text: str, base_url: str = "") -> tuple[Recording, list[str]]:
    """Parse pipe-separated keyword lines (e.g. `FILL | #user | demo`) into a Recording + expected results."""
    steps: list[RecordedStep] = []
    assertions: list[AssertionSpec] = []
    expected_list: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        kw = parts[0].upper()
        if kw == "ASSERT":
            exp = parts[1] if len(parts) > 1 else ""
            loc = parts[2] if len(parts) > 2 else ""
            if exp:
                expected_list.append(exp)
                spec = _spec_from_expected(f"A{len(assertions) + 1}", exp)
                if loc:
                    spec.target_locator = loc
                if steps:
                    spec.step_id = steps[-1].step_id
                assertions.append(spec)
            continue

        action = KEYWORD_MAP.get(kw)
        if action is None:
            raise ValueError(f"Unknown keyword '{parts[0]}' in line: {line}")

        arg1 = parts[1] if len(parts) > 1 else ""
        arg2 = parts[2] if len(parts) > 2 else ""
        if action in ("navigate", "press_key", "wait_for_text", "wait_for_url", "scroll", "switch_tab", "switch_frame"):
            steps.append(
                RecordedStep(
                    index=len(steps) + 1,
                    action=action,  # type: ignore[arg-type]
                    value=arg1,
                    source="keyword",
                )
            )
            if action == "navigate" and not base_url:
                base_url = arg1
        elif action in ("extract_value", "set_variable"):
            locs = [RecordedLocator(strategy="css", value=arg1)] if (action == "extract_value" and arg1) else []
            steps.append(
                RecordedStep(
                    index=len(steps) + 1,
                    action=action,  # type: ignore[arg-type]
                    locators=locs,
                    variable_name=arg2 if action == "extract_value" else arg1,
                    value=arg2 if action == "set_variable" else "",
                    source="keyword",
                )
            )
        else:
            locs = [RecordedLocator(strategy="css", value=arg1)] if arg1 else []
            steps.append(
                RecordedStep(
                    index=len(steps) + 1,
                    action=action,  # type: ignore[arg-type]
                    locators=locs,
                    value=arg2,
                    source="keyword",
                )
            )

    rec = Recording(base_url=base_url, source="keyword", steps=steps, assertions=assertions)
    return rec, expected_list


def parse_bdd_text(text: str) -> tuple[str, str]:
    """Convert Given/When/Then text into (instruction, |-separated expected_results)."""
    instructions: list[str] = []
    expected: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("then ") or low.startswith("and verify ") or low.startswith("and should "):
            cleaned = line.split(" ", 1)[1].strip()
            for prefix in ("should see ", "verify ", "user sees ", "the text "):
                if cleaned.lower().startswith(prefix):
                    cleaned = cleaned[len(prefix) :].strip().strip('"').strip("'")
            expected.append(cleaned)
        else:
            instructions.append(line)
    return "\n".join(instructions), " | ".join(expected)


def import_test_cases_from_file(path: Path) -> list[dict[str, Any]]:
    """Load test case definitions from CSV, Excel (.xlsx), or JSON."""
    suf = path.suffix.lower()
    rows: list[dict[str, Any]] = []
    if suf == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            rows = [dict(r) for r in csv.DictReader(f)]
    elif suf == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data if isinstance(data, list) else data.get("test_cases", [])
    elif suf == ".xlsx":
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        headers = [str(h or "").strip() for h in next(it, ())]
        for r in it:
            if any(v is not None for v in r):
                rows.append({headers[i]: ("" if v is None else str(v)) for i, v in enumerate(r) if i < len(headers)})
    else:
        raise ValueError(f"Unsupported test case import format: {path.suffix}")
    return rows
