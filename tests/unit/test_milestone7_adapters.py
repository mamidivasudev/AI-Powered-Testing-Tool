"""Milestone 7 tests: API, DB, Visual Regression, Accessibility, Performance adapters."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from adapters.a11y_perf_adapter import AccessibilityAdapter, PerformanceAdapter
from adapters.api_adapter import APITestAdapter
from adapters.db_adapter import DBValidationAdapter
from adapters.visual_adapter import VisualRegressionAdapter
from config.settings import AppSettings
from core.browser.engine import BrowserEngine
from core.models import ExecutionStatus
from database.repositories.db import DatabaseManager
from demo_application.server import HMSDemoServer
from services.test_cases.service import TestCaseService


def test_api_adapter_and_safety_block() -> None:
    server = HMSDemoServer()
    base = server.start()
    try:
        api = APITestAdapter()
        rep = api.execute_request("GET", f"{base}/login", expected_status=200, body_contains="Login", max_response_ms=5000)
        assert rep.status == ExecutionStatus.PASS

        blocked = api.execute_request("DELETE", f"{base}/delete")
        assert blocked.status == ExecutionStatus.BLOCKED
    finally:
        server.stop()


def test_db_validation_adapter_read_only_and_queries(tmp_path: Path) -> None:
    db_file = tmp_path / "val.db"
    db = DatabaseManager(db_path=db_file)
    TestCaseService(db).create(name="PatientFlow", instruction="Register", expected_results="PAT-1001")

    adapter = DBValidationAdapter(f"sqlite:///{db_file}")
    out_ex = adapter.assert_record_exists("SELECT * FROM test_cases WHERE name = :n", {"n": "PatientFlow"})
    assert out_ex.passed is True

    out_fld = adapter.assert_field_equals("SELECT expected_results FROM test_cases WHERE name = :n", "expected_results", "PAT-1001", {"n": "PatientFlow"})
    assert out_fld.passed is True

    # Destructive query is blocked by default
    out_bad = adapter.assert_record_exists("DELETE FROM test_cases")
    assert out_bad.passed is False
    assert "BLOCKED" in out_bad.evidence


def test_visual_regression_adapter(tmp_path: Path) -> None:
    vis = VisualRegressionAdapter(baselines_dir=tmp_path / "baselines")
    img1 = tmp_path / "shot1.png"
    img2 = tmp_path / "shot2.png"

    im = Image.new("RGB", (200, 120), color=(20, 30, 50))
    im.save(img1)
    vis.approve_baseline("login_page", img1)

    same = vis.compare("login_page", img1, threshold_percent=0.5)
    assert same.passed is True
    assert same.diff_percent == 0.0

    im2 = im.copy()
    ImageDraw.Draw(im2).rectangle([10, 10, 150, 100], fill=(240, 50, 50))
    im2.save(img2)
    changed = vis.compare("login_page", img2, threshold_percent=1.0)
    assert changed.passed is False
    assert changed.diff_percent > 1.0
    assert Path(changed.diff_image_path).exists()


def test_accessibility_and_performance_adapters() -> None:
    server = HMSDemoServer()
    base = server.start()
    cfg = AppSettings().execution
    cfg.headless = True
    browser = BrowserEngine(config=cfg)
    try:
        browser.start()
        browser.navigate(f"{base}/login")
        a11y = AccessibilityAdapter().audit(browser)
        assert "cannot establish full WCAG compliance" in a11y.disclaimer
        perf = PerformanceAdapter().measure(browser, max_load_ms=10000.0)
        assert perf.within_threshold is True
    finally:
        browser.close()
        server.stop()
