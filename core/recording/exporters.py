"""Export Recordings to standalone Playwright Python scripts and JSON (Section 9)."""

from __future__ import annotations

import re

from core.models import AssertionType, Recording
from services.recordings.service import validate_recording_secret_free


_PH_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def _py_expr_for_value(val: str) -> str:
    """Convert a template string with {{VAR}} into an os.environ expression without secrets."""
    if not val:
        return '""'
    m = _PH_RE.fullmatch(val.strip())
    if m:
        return f'os.environ[{m.group(1)!r}]'
    if not _PH_RE.search(val):
        return repr(val)

    def _repl(match: re.Match[str]) -> str:
        return "{" + f'os.environ[{match.group(1)!r}]' + "}"

    # Escape braces first, then inject f-string placeholders
    escaped = val.replace("{", "{{").replace("}", "}}")
    # Restore {{VAR}} pattern from doubled braces {{{{VAR}}}}
    escaped = re.sub(r"\{\{\{\{([A-Za-z0-9_]+)\}\}\}\}", _repl, escaped)
    return "f" + repr(escaped)


def export_playwright_python(recording: Recording) -> str:
    """Generate a standalone sync_playwright Python script with env-var secrets and expect()."""
    validate_recording_secret_free(recording)
    lines = [
        '"""Standalone Playwright script exported from RecordOnce AI."""',
        "",
        "import os",
        "from playwright.sync_api import expect, sync_playwright",
        "",
        "",
        "def run() -> None:",
        "    with sync_playwright() as p:",
        "        browser = p.chromium.launch(headless=False)",
        "        context = browser.new_context()",
        "        page = context.new_page()",
        f"        page.goto({repr(recording.base_url)})",
    ]
    for step in recording.steps:
        loc_val = step.locators[0].value if step.locators else ""
        if step.action == "navigate":
            lines.append(f"        page.goto({_py_expr_for_value(step.value)})")
        elif step.action == "click" and loc_val:
            lines.append(f"        page.locator({repr(loc_val)}).click()")
        elif step.action == "fill" and loc_val:
            lines.append(f"        page.locator({repr(loc_val)}).fill({_py_expr_for_value(step.value)})")
        elif step.action == "select_option" and loc_val:
            lines.append(f"        page.locator({repr(loc_val)}).select_option({_py_expr_for_value(step.value)})")
        elif step.action == "check" and loc_val:
            lines.append(f"        page.locator({repr(loc_val)}).check()")
        elif step.action == "uncheck" and loc_val:
            lines.append(f"        page.locator({repr(loc_val)}).uncheck()")
        elif step.action == "press_key":
            lines.append(f"        page.keyboard.press({repr(step.value or 'Enter')})")
        elif step.action == "hover" and loc_val:
            lines.append(f"        page.locator({repr(loc_val)}).hover()")
        elif step.action == "wait_for_text":
            lines.append(f"        page.get_by_text({repr(step.value)}).first.wait_for(state='visible')")

    for a in recording.assertions:
        target = f"page.locator({repr(a.target_locator)})" if a.target_locator else 'page.locator("body")'
        if a.assertion_type == AssertionType.TEXT_CONTAINS:
            lines.append(f"        expect({target}).to_contain_text({repr(a.expected_value)})")
        elif a.assertion_type == AssertionType.TEXT_EXACT:
            lines.append(f"        expect({target}).to_have_text({repr(a.expected_value)})")
        elif a.assertion_type == AssertionType.URL_MATCH:
            lines.append(f"        expect(page).to_have_url({repr(a.expected_value)})")
        elif a.assertion_type == AssertionType.TITLE_MATCH:
            lines.append(f"        expect(page).to_have_title({repr(a.expected_value)})")
        elif a.assertion_type == AssertionType.ELEMENT_VISIBLE and a.target_locator:
            lines.append(f"        expect(page.locator({repr(a.target_locator)})).to_be_visible()")

    lines.extend(
        [
            "        browser.close()",
            "",
            "",
            'if __name__ == "__main__":',
            "    run()",
            "",
        ]
    )
    return "\n".join(lines)


def export_recording_json(recording: Recording) -> str:
    validate_recording_secret_free(recording)
    return recording.model_dump_json(indent=2)


def import_recording_json(raw_json: str) -> Recording:
    rec = Recording.model_validate_json(raw_json)
    validate_recording_secret_free(rec)
    return rec
