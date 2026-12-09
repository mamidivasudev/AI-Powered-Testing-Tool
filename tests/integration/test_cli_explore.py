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
