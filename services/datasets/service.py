"""CSV, Excel, JSON, and synthetic variable dataset service (Section 23)."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from openpyxl import load_workbook

from database.models.entities import TestDatasetRow
from database.repositories.db import DatabaseManager
from services.datasets.variables import SyntheticDataGenerator

_SENSITIVE_COL_TOKENS = ("password", "secret", "token", "api_key", "pin")


class DatasetService:
    """Loads, stores, and renders data-driven test rows."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def parse_file(file_path: Path) -> tuple[str, list[dict[str, Any]]]:
        suffix = file_path.suffix.lower()
        if suffix == ".json":
            data = json.loads(file_path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
                raise ValueError("JSON dataset must be a list of objects")
            return "json", [dict(row) for row in data]

        if suffix == ".csv":
            with file_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f, restval="")
                rows_csv = []
                for row in reader:
                    # DictReader stores surplus cells under key None; drop them, normalise None -> ""
                    rows_csv.append({str(k).strip(): ("" if v is None else v) for k, v in row.items() if k is not None})
                return "csv", rows_csv

        if suffix in (".xlsx", ".xlsm"):
            wb = load_workbook(filename=file_path, read_only=True, data_only=True)
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            try:
                header_row = next(rows_iter)
            except StopIteration:
                wb.close()
                raise ValueError("Excel dataset is empty (no header row)") from None
            headers = [str(h).strip() if h is not None else "" for h in header_row]
            rows: list[dict[str, Any]] = []
            for raw in rows_iter:
                if all(v is None for v in raw):
                    continue
                rows.append(
                    {
                        headers[i]: ("" if i >= len(raw) or raw[i] is None else raw[i])
                        for i in range(len(headers))
                        if headers[i]  # skip columns without a header
                    }
                )
            wb.close()
            return "excel", rows

        raise ValueError(f"Unsupported dataset format: {suffix}")

    def save_dataset(self, name: str, source_type: str, rows: list[dict[str, Any]]) -> TestDatasetRow:
        with self.db.session() as db:
            existing = db.query(TestDatasetRow).filter_by(name=name.strip()).first()
            payload = json.dumps(rows)
            if existing:
                existing.source_type = source_type
                existing.rows_json = payload
                row = existing
            else:
                row = TestDatasetRow(name=name.strip(), source_type=source_type, rows_json=payload)
                db.add(row)
            db.commit()
            db.refresh(row)
            return row

    def list_datasets(self) -> list[TestDatasetRow]:
        with self.db.session() as db:
            return db.query(TestDatasetRow).order_by(TestDatasetRow.id.desc()).all()

    @staticmethod
    def get_rows(dataset: TestDatasetRow, enabled_only: bool = False) -> list[dict[str, Any]]:
        rows = list(json.loads(dataset.rows_json or "[]"))
        if enabled_only:
            return [r for r in rows if r.get("__enabled", True) is not False]
        return rows

    @staticmethod
    def extract_row_expected(row: dict[str, Any]) -> list[str]:
        """Return per-row expected results from EXPECTED_RESULT / expected_result / EXPECTED."""
        for key in ("EXPECTED_RESULT", "expected_result", "EXPECTED", "expected"):
            raw = row.get(key)
            if raw is not None and str(raw).strip():
                return [part.strip() for part in str(raw).split("|") if part.strip()]
        return []

    @staticmethod
    def mask_sensitive_row(row: dict[str, Any]) -> dict[str, Any]:
        """Mask sensitive columns for safe preview/logging."""
        masked: dict[str, Any] = {}
        for k, v in row.items():
            low = str(k).lower()
            if any(tok in low for tok in _SENSITIVE_COL_TOKENS) and v:
                masked[k] = "***"
            else:
                masked[k] = v
        return masked

    @staticmethod
    def render_template(
        template: str,
        row: dict[str, Any],
        scoped_vars: dict[str, str] | None = None,
        seed: int | None = None,
    ) -> str:
        """Substitute {{column}}, scoped variables, and synthetic generators."""
        out = SyntheticDataGenerator(seed=seed).render(template)
        if scoped_vars:
            for k, v in scoped_vars.items():
                out = out.replace(f"{{{{{k}}}}}", str(v))
        for k, v in row.items():
            out = out.replace(f"{{{{{k}}}}}", "" if v is None else str(v))
        return out
