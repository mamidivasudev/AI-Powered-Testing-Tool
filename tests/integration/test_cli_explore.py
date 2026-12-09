"""`cli.py explore` (Auto Explore Menus for CI)."""

from __future__ import annotations

import pytest

import cli
from demo_application.server import HMSDemoServer


@pytest.fixture()
def hms_url():
    server = HMSDemoServer()
    base = server.start()
    try:
        yield base
    finally:
        server.stop()


def test_cli_explore_passes_on_demo_app(hms_url: str, monkeypatch, capsys) -> None:
    monkeypatch.setenv("RECORDONCE_USERNAME", "demo")
    monkeypatch.setenv("RECORDONCE_PASSWORD", "demo123")
    code = cli.main(["explore", "--url", f"{hms_url}/login", "--junit"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "[PASS]" in out and "JUnit XML written" in out
    assert "demo123" not in out  # secrets never echoed
    assert "logout" not in out.lower().replace("logged in", "")


def test_cli_explore_rejects_bad_url(capsys) -> None:
    assert cli.main(["explore", "--url", "ftp://x/y"]) == 2
    assert cli.main(["explore", "--url", "http://127.0.0.1:notaport/"]) == 2
    assert "Invalid" in capsys.readouterr().err


def test_cli_explore_wrong_password_fails_with_exit_1(hms_url: str, monkeypatch, capsys) -> None:
    monkeypatch.setenv("RECORDONCE_USERNAME", "demo")
    monkeypatch.setenv("RECORDONCE_PASSWORD", "wrong-password")
    assert cli.main(["explore", "--url", f"{hms_url}/login"]) == 1
    assert "Auto-login failed" in capsys.readouterr().out


def test_cli_explore_deep_tests_forms_but_never_posts_without_flag(hms_url: str, monkeypatch, capsys) -> None:
    monkeypatch.setenv("RECORDONCE_USERNAME", "demo")
    monkeypatch.setenv("RECORDONCE_PASSWORD", "demo123")
    code = cli.main(["explore", "--url", f"{hms_url}/login", "--deep"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Form checks run:" in out
    assert "Search" in out  # the GET search form was exercised
    assert "skipped: POST forms need --submit-forms" in out or "skipped" in out


def test_cli_restore_backup(tmp_path, capsys) -> None:
    import zipfile

    assert cli.main(["restore-backup", "--zip", str(tmp_path / "missing.zip")]) == 2
    z = tmp_path / "b.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("projects.json", "[]")
        zf.writestr("../evil.txt", "x")
    assert cli.main(["restore-backup", "--zip", str(z)]) == 0
    assert "projects.json" in capsys.readouterr().out


def test_demo_app_runs_standalone_for_ci() -> None:
    import subprocess
    import sys
    import urllib.request

    proc = subprocess.Popen(
        [sys.executable, "-m", "demo_application", "--port", "0"], stdout=subprocess.PIPE, text=True
    )
    try:
        base = proc.stdout.readline().strip()
        assert base.startswith("http://127.0.0.1:")
        assert urllib.request.urlopen(f"{base}/login", timeout=5).status == 200
    finally:
        proc.terminate()
        proc.wait(timeout=10)
