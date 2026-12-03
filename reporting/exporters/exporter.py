"""HTML (Jinja2), PDF (ReportLab), Excel (OpenPyXL), and JSON report exporters (Section 35)."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Template
from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from config.settings import REPORTS_DIR
from core.models import ExecutionReport


_HTML_TEMPLATE = Template(
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>RecordOnce AI Report - {{ report.run_id }}</title>
<style>
  body { font-family: Segoe UI, Arial, sans-serif; margin: 24px; background: #f8fafc; color: #0f172a; }
  .card { background: #fff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 16px; margin-bottom: 16px; }
  .badge { display: inline-block; padding: 4px 10px; border-radius: 999px; font-weight: 700; color: #fff;
           background: {% if report.status.value == 'PASS' %}#16a34a{% elif report.status.value == 'BLOCKED' %}#d97706{% else %}#dc2626{% endif %}; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; }
  th, td { border: 1px solid #e2e8f0; padding: 8px; text-align: left; font-size: 13px; }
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
  </div>
  <div class="card">
    <h2>Goals &amp; Assertions</h2>
    <table>
      <tr><th>ID</th><th>Description</th><th>Expected</th><th>Actual</th><th>Status</th></tr>
      {% for g in report.goals %}
      <tr><td>{{ g.goal_id }}</td><td>{{ g.description }}</td><td>{{ g.expected_result }}</td><td>{{ g.actual_result }}</td><td>{{ g.status.value }}</td></tr>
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
</body>
</html>"""
)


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
        out.write_text(_HTML_TEMPLATE.render(report=report), encoding="utf-8")
        return out

    def export_excel(self, report: ExecutionReport) -> Path:
        out = self.output_dir / f"report_{report.run_id}.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Summary"
        ws.append(["Run ID", report.run_id])
        ws.append(["Status", report.status.value])
        ws.append(["URL", report.url])
        ws.append(["Objective", report.objective])
        ws.append(["Duration (s)", report.duration_seconds])
        ws.append(["Total Actions", report.total_actions])
        ws.append(["AI Requests", report.ai_request_count])
        ws.append(["Summary", report.summary])

        steps_ws = wb.create_sheet("Steps")
        steps_ws.append(["Step", "Tool", "Status", "Result", "URL"])
        for s in report.steps:
            steps_ws.append([s.step_number, s.tool_name, s.status, s.result_summary, s.url])

        goals_ws = wb.create_sheet("Goals")
        goals_ws.append(["Goal ID", "Description", "Expected", "Actual", "Status"])
        for g in report.goals:
            goals_ws.append([g.goal_id, g.description, g.expected_result, g.actual_result, g.status.value])

        wb.save(out)
        return out

    def export_pdf(self, report: ExecutionReport) -> Path:
        out = self.output_dir / f"report_{report.run_id}.pdf"
        c = canvas.Canvas(str(out), pagesize=letter)
        y = 750
        lines = [
            f"RecordOnce AI Execution Report — {report.run_id}",
            f"Status: {report.status.value} | Duration: {report.duration_seconds}s | Actions: {report.total_actions}",
            f"URL: {report.url}",
            f"Objective: {report.objective[:100]}",
            f"Summary: {report.summary[:100]}",
            "",
            "Steps:",
        ] + [f"  {s.step_number}. [{s.status}] {s.tool_name}: {s.result_summary[:85]}" for s in report.steps]
        for line in lines:
            c.drawString(40, y, line)
            y -= 18
            if y < 60:
                c.showPage()
                y = 750
        c.save()
        return out
