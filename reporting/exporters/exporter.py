"""HTML (Jinja2), PDF (ReportLab), Excel (OpenPyXL), and JSON report exporters (Section 35)."""

from __future__ import annotations

import csv
import os
from html import escape
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from jinja2 import Environment
from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from config.settings import REPORTS_DIR
from core.models import ExecutionReport


# autoescape=True: report content comes from the tested application and from the LLM, so it is
# untrusted and must never be able to inject HTML/JS into the exported report.
_ENV = Environment(autoescape=True)

_HTML_TEMPLATE = _ENV.from_string(
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>RecordOnce AI Report - {{ report.run_id }}</title>
<style>
  body { font-family: Segoe UI, Arial, sans-serif; margin: 24px; background: #f8fafc; color: #0f172a; }
  .card { background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 16px; margin-bottom: 16px; }
  .badge { display: inline-block; padding: 4px 10px; border-radius: 999px; font-weight: 700; color: #fff;
           background: {{ badge_color }}; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; }
  th, td { border: 1px solid #e2e8f0; padding: 8px; text-align: left; font-size: 13px; vertical-align: top; }
  th { background: #f1f5f9; }
</style>
</head>
<body>
  <div class="card">
    <h1>RecordOnce AI — Execution Report</h1>
    <p><strong>Run ID:</strong> {{ report.run_id }} &nbsp;|&nbsp; <span class="badge">{{ report.status.value }}</span></p>
    <p><strong>URL:</strong> {{ report.url }}</p>
    <p><strong>Objective:</strong> {{ report.objective }}</p>
    <p><strong>Duration:</strong> {{ report.duration_seconds }}s &nbsp;|&nbsp; <strong>Actions:</strong> {{ report.total_actions }} &nbsp;|&nbsp; <strong>AI Requests:</strong> {{ report.ai_request_count }}</p>
    <p><strong>Summary:</strong> {{ report.summary }}</p>
    {% if report.status.value == 'REVIEW REQUIRED' %}<p><strong>Note:</strong> AI-selected assertions need human review.</p>{% endif %}
  </div>
  <div class="card">
    <h2>Goals</h2>
    <table>
      <tr><th>ID</th><th>Description</th><th>Expected</th><th>Actual</th><th>Status</th></tr>
      {% for g in report.goals %}
      <tr><td>{{ g.goal_id }}</td><td>{{ g.description }}</td><td>{{ g.expected_result }}</td><td>{{ g.actual_result }}</td><td>{{ g.status.value }}</td></tr>
      {% endfor %}
    </table>
  </div>
  <div class="card">
    <h2>Assertions</h2>
    <table>
      <tr><th>ID</th><th>Result</th><th>Expected</th><th>Actual</th><th>Evidence</th></tr>
      {% for a in report.assertions %}
      <tr><td>{{ a.assertion_id }}</td><td>{{ 'PASS' if a.passed else 'FAIL' }}</td><td>{{ a.expected_value }}</td><td>{{ a.actual_value }}</td><td>{{ a.evidence }}</td></tr>
      {% endfor %}
    </table>
  </div>
  <div class="card">
    <h2>Execution Steps</h2>
    <table>
      <tr><th>#</th><th>Tool</th><th>Status</th><th>Result</th></tr>
      {% for s in report.steps %}
      <tr><td>{{ s.step_number }}</td><td>{{ s.tool_name }}</td><td>{{ s.status }}</td><td>{{ s.result_summary }}</td></tr>
      {% endfor %}
    </table>
  </div>
  {% if report.safety_events %}
  <div class="card">
    <h2>Safety Events</h2>
    <ul>{% for ev in report.safety_events %}<li>{{ ev }}</li>{% endfor %}</ul>
  </div>
  {% endif %}
  {% if report.console_errors or report.failed_requests or report.dialogs %}
  <div class="card">
    <h2>Browser Evidence</h2>
    {% if report.console_errors %}<h3>Console errors</h3><ul>{% for e in report.console_errors %}<li>{{ e }}</li>{% endfor %}</ul>{% endif %}
    {% if report.failed_requests %}<h3>Failed requests</h3><ul>{% for e in report.failed_requests %}<li>{{ e }}</li>{% endfor %}</ul>{% endif %}
    {% if report.dialogs %}<h3>JavaScript dialogs</h3><ul>{% for e in report.dialogs %}<li>{{ e }}</li>{% endfor %}</ul>{% endif %}
  </div>
  {% endif %}
  {% if report.failure_analysis %}
  <div class="card">
    <h2>Failure Analysis</h2>
    <p><strong>Category:</strong> {{ report.failure_analysis.get('likely_category', '') }}</p>
    <p>{{ report.failure_analysis.get('failure_summary', '') }}</p>
    <h3>Confirmed facts</h3><ul>{% for f in report.failure_analysis.get('confirmed_facts', []) %}<li>{{ f }}</li>{% endfor %}</ul>
    <h3>AI hypotheses (unverified)</h3><ul>{% for f in report.failure_analysis.get('ai_hypotheses', []) %}<li>{{ f }}</li>{% endfor %}</ul>
  </div>
  {% endif %}
  {% if report.trace_path %}<div class="card"><strong>Playwright trace:</strong> {{ report.trace_path }}</div>{% endif %}
</body>
</html>"""
)

_BADGES = {"PASS": "#16a34a", "BLOCKED": "#d97706", "REVIEW REQUIRED": "#d97706"}

# Fonts tried (in order) so non-Latin text (Telugu, Hindi, ...) can be rendered in the PDF.
_FONT_CANDIDATES = [
    os.environ.get("RECORDONCE_PDF_FONT", ""),
    r"C:\Windows\Fonts\Nirmala.ttf",
    r"C:\Windows\Fonts\arialuni.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
]
_FONT_NAME: str | None = None


def _pdf_font() -> str:
    """Register the first available Unicode TrueType font once; fall back to Helvetica."""
    global _FONT_NAME
    if _FONT_NAME is not None:
        return _FONT_NAME
    for cand in _FONT_CANDIDATES:
        if cand and Path(cand).is_file():
            try:
                pdfmetrics.registerFont(TTFont("RecordOnceUnicode", cand))
                _FONT_NAME = "RecordOnceUnicode"
                return _FONT_NAME
            except Exception:  # noqa: BLE001
                continue
    _FONT_NAME = "Helvetica"
    return _FONT_NAME


def _safe_cell_value(value: Any) -> Any:
    return value


def _append_row(ws, values: list[Any]) -> None:  # type: ignore[no-untyped-def]
    """Append a row; text starting with = + - @ is forced to plain text (blocks formula injection)."""
    ws.append(values)
    for cell in ws[ws.max_row]:
        if isinstance(cell.value, str) and cell.value[:1] in ("=", "+", "-", "@"):
            cell.data_type = "s"


class ReportExporter:
    """Exports ExecutionReport objects to JSON, HTML, PDF, and Excel."""

    def __init__(self, output_dir: Path | None = None) -> None:
        self.output_dir = output_dir or REPORTS_DIR
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def export_json(self, report: ExecutionReport) -> Path:
        out = self.output_dir / f"report_{report.run_id}.json"
        out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return out

    def export_html(self, report: ExecutionReport) -> Path:
        out = self.output_dir / f"report_{report.run_id}.html"
        out.write_text(
            _HTML_TEMPLATE.render(report=report, badge_color=_BADGES.get(report.status.value, "#dc2626")),
            encoding="utf-8",
        )
        return out

    def export_excel(self, report: ExecutionReport) -> Path:
        out = self.output_dir / f"report_{report.run_id}.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Summary"
        for row in (
            ["Run ID", report.run_id],
            ["Status", report.status.value],
            ["URL", report.url],
            ["Objective", report.objective],
            ["Duration (s)", report.duration_seconds],
            ["Total Actions", report.total_actions],
            ["AI Requests", report.ai_request_count],
            ["Summary", report.summary],
            ["Trace", report.trace_path],
        ):
            _append_row(ws, row)

        steps_ws = wb.create_sheet("Steps")
        _append_row(steps_ws, ["Step", "Tool", "Status", "Result", "URL"])
        for s in report.steps:
            _append_row(steps_ws, [s.step_number, s.tool_name, s.status, s.result_summary, s.url])

        goals_ws = wb.create_sheet("Goals")
        _append_row(goals_ws, ["Goal ID", "Description", "Expected", "Actual", "Status"])
        for g in report.goals:
            _append_row(goals_ws, [g.goal_id, g.description, g.expected_result, g.actual_result, g.status.value])

        as_ws = wb.create_sheet("Assertions")
        _append_row(as_ws, ["ID", "Passed", "Expected", "Actual", "Evidence"])
        for a in report.assertions:
            _append_row(as_ws, [a.assertion_id, "PASS" if a.passed else "FAIL", a.expected_value, a.actual_value, a.evidence])

        ev_ws = wb.create_sheet("Evidence")
        _append_row(ev_ws, ["Type", "Detail"])
        for e in report.safety_events:
            _append_row(ev_ws, ["Safety", e])
        for e in report.console_errors:
            _append_row(ev_ws, ["Console error", e])
        for e in report.failed_requests:
            _append_row(ev_ws, ["Failed request", e])
        for e in report.dialogs:
            _append_row(ev_ws, ["Dialog", e])

        wb.save(out)
        return out

    def export_pdf(self, report: ExecutionReport) -> Path:
        out = self.output_dir / f"report_{report.run_id}.pdf"
        font = _pdf_font()
        styles = getSampleStyleSheet()
        body = ParagraphStyle("Body", parent=styles["BodyText"], fontName=font, fontSize=9, leading=12)
        head = ParagraphStyle("Head", parent=styles["Heading2"], fontName=font, fontSize=12, spaceBefore=8)
        title = ParagraphStyle("Title2", parent=styles["Title"], fontName=font, fontSize=16)

        def p(text: str, style: ParagraphStyle = body) -> Paragraph:
            safe = escape(str(text))
            if font == "Helvetica":  # cannot render non-Latin-1 glyphs with the built-in font
                safe = safe.encode("latin-1", "replace").decode("latin-1")
            return Paragraph(safe, style)

        flow: list[Any] = [
            p(f"RecordOnce AI Execution Report - {report.run_id}", title),
            p(f"Status: {report.status.value}   Duration: {report.duration_seconds}s   Actions: {report.total_actions}"),
            p(f"URL: {report.url}"),
            p(f"Objective: {report.objective}"),
            p(f"Summary: {report.summary}"),
            Spacer(1, 4 * mm),
            p("Goals", head),
        ]
        for g in report.goals:
            flow.append(p(f"[{g.status.value}] {g.goal_id}: {g.description}  (expected: {g.expected_result})"))
        flow.append(p("Assertions", head))
        for a in report.assertions:
            flow.append(p(f"[{'PASS' if a.passed else 'FAIL'}] {a.assertion_id}: expected '{a.expected_value}', actual '{a.actual_value[:150]}'"))
        flow.append(p("Steps", head))
        for s in report.steps:
            flow.append(p(f"{s.step_number}. [{s.status}] {s.tool_name}: {s.result_summary}"))
        for label, items in (
            ("Safety events", report.safety_events),
            ("Console errors", report.console_errors),
            ("Failed requests", report.failed_requests),
            ("Dialogs", report.dialogs),
        ):
            if items:
                flow.append(p(label, head))
                flow.extend(p(f"- {i}") for i in items)
        if report.failure_analysis:
            fa = report.failure_analysis
            flow.append(p("Failure analysis", head))
            flow.append(p(f"Category: {fa.get('likely_category', '')}"))
            flow.append(p(str(fa.get("failure_summary", ""))))
            flow.extend(p(f"- {f}") for f in fa.get("confirmed_facts", []))

        SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm).build(flow)
        return out

    def export_csv(self, report: ExecutionReport) -> Path:
        """Export step-level & assertion-level results to CSV."""
        out = self.output_dir / f"report_{report.run_id}.csv"
        with out.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Run ID", "Test Case", "Mode", "Status", "Failure Category", "Duration (s)", "URL", "Objective"])
            writer.writerow([
                report.run_id,
                report.test_case_name or str(report.test_case_id or ""),
                report.mode,
                report.status.value,
                report.failure_category,
                report.duration_seconds,
                report.url,
                report.objective,
            ])
            writer.writerow([])
            writer.writerow(["Assertion ID", "Passed", "Expected", "Actual", "Evidence"])
            for a in report.assertions:
                writer.writerow([a.assertion_id, a.passed, a.expected_value, a.actual_value[:200], a.evidence])
            writer.writerow([])
            writer.writerow(["Step #", "Phase", "Tool", "Status", "Source", "Summary"])
            for s in report.steps:
                writer.writerow([s.step_number, s.phase, s.tool_name, s.status, s.source, s.result_summary])
        return out

    def export_junit_xml(self, reports: list[ExecutionReport], suite_name: str = "RecordOnceAI") -> Path:
        """Export one or more ExecutionReports in standard JUnit XML format for CI/CD."""
        name_suffix = reports[0].run_id if len(reports) == 1 else "suite"
        out = self.output_dir / f"junit_{name_suffix}.xml"
        failures = sum(1 for r in reports if r.status.value == "FAIL")
        errors = sum(1 for r in reports if r.status.value in ("ERROR", "BLOCKED", "INCOMPLETE"))
        skipped = sum(1 for r in reports if r.status.value in ("SKIPPED", "CANCELLED"))
        total_time = sum(float(r.duration_seconds or 0.0) for r in reports)

        ts = ET.Element(
            "testsuite",
            name=suite_name,
            tests=str(len(reports)),
            failures=str(failures),
            errors=str(errors),
            skipped=str(skipped),
            time=f"{total_time:.2f}",
        )
        for rep in reports:
            tc_name = rep.test_case_name or rep.objective[:60] or rep.run_id
            tc = ET.SubElement(
                ts,
                "testcase",
                classname=rep.project_name or "RecordOnceAI",
                name=tc_name,
                time=f"{rep.duration_seconds:.2f}",
            )
            if rep.status.value == "FAIL":
                fail = ET.SubElement(tc, "failure", message=rep.summary or "Assertion failed")
                fail.text = "\n".join(
                    f"{a.assertion_id}: expected={a.expected_value}, actual={a.actual_value}"
                    for a in rep.assertions
                    if not a.passed
                )
            elif rep.status.value in ("ERROR", "BLOCKED", "INCOMPLETE"):
                err = ET.SubElement(tc, "error", message=rep.summary or rep.status.value)
                err.text = rep.summary
            elif rep.status.value in ("SKIPPED", "CANCELLED"):
                ET.SubElement(tc, "skipped", message=rep.summary or rep.status.value)

        ET.ElementTree(ts).write(out, encoding="utf-8", xml_declaration=True)
        return out
