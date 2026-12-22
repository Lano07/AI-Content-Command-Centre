"""The `accc` command line, run in-process with Typer's test runner."""

from __future__ import annotations

import io
import shutil
import socket
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from accc.cli import app, main
from accc.cli.agent import _parse_params
from accc.cli.doctor import MIN_NODE, parse_node_version
from accc.config import get_settings, load_settings
from accc.database.migrate import current_revision, head_revision
from accc.database.session import Database

REPO = Path(__file__).resolve().parents[4]
runner = CliRunner()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def cli_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copy(REPO / ".env.example", home / ".env.example")
    monkeypatch.setenv("ACCC_HOME", str(home))
    monkeypatch.setenv("ACCC_PORT", str(free_port()))
    get_settings.cache_clear()
    yield home
    get_settings.cache_clear()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.startswith("accc ")


def test_init_sets_everything_up_without_printing_secrets(cli_home: Path) -> None:
    result = runner.invoke(app, ["init"])
    assert result.exit_code == 0, result.output
    settings = load_settings(home=cli_home)
    assert settings.secret_problems() == []
    for secret in (settings.operator_token, settings.agent_token, settings.worker_token):
        assert secret is not None
        assert secret.get_secret_value() not in result.output
    db = Database(settings.sqlalchemy_url)
    try:
        assert current_revision(db.engine) == head_revision()
    finally:
        db.dispose()
    assert "registries synchronised" in result.output
    again = runner.invoke(app, ["init"])  # safe to run twice
    assert again.exit_code == 0
    assert load_settings(home=cli_home).operator_token == settings.operator_token


def test_doctor_fails_when_paid_claude_billing_is_configured(
    cli_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner.invoke(app, ["init"])
    clean = runner.invoke(app, ["doctor"])
    assert "[  OK] zero-spend" in clean.output
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-placeholder-for-test")
    flagged = runner.invoke(app, ["doctor"])
    assert flagged.exit_code == 1
    assert "[FAIL] zero-spend" in flagged.output
    assert "ANTHROPIC_API_KEY is set (environment)" in flagged.output
    assert "sk-ant-placeholder-for-test" not in flagged.output


def test_registry_check(cli_home: Path) -> None:
    result = runner.invoke(app, ["registry", "check"])
    assert result.exit_code == 0, result.output
    assert "registry files are valid" in result.output
    assert "run_generation=required" in result.output
    (cli_home / "workflows" / "broken.json").write_text("{", encoding="utf-8")
    broken = runner.invoke(app, ["registry", "check"])
    assert broken.exit_code == 1
    assert "invalid JSON" in broken.output


def test_agent_commands_explain_when_the_server_is_down(cli_home: Path) -> None:
    runner.invoke(app, ["init"])
    result = runner.invoke(app, ["jobs", "list"])
    assert result.exit_code == 1
    assert "cannot reach the command centre" in result.output


def test_a_jobs_log_shows_why_it_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    job: dict[str, Any] = {
        "id": "job_1", "title": "Moving scene 1", "status": "failed", "attempt": 1,
        "max_attempts": 3, "progress": 0.5, "progress_message": "", "events": [], "assets": [],
        "workflow_id": "video.wan-scenes@1", "provider_id": "kaggle-free",
        "error_code": "kaggle_run_failed", "error_message": "the Kaggle run failed: ValueError",
        "metrics": {"minutes_on_kaggle": 12.4, "peak_gpu_memory_gb": None, "without_clip": []},
        "log_tail": '10:00:01 kaggle: error\n10:00:02 on Kaggle:   File "run.py", line 7',
    }  # fmt: skip
    client = SimpleNamespace(get=lambda path: job)
    monkeypatch.setattr("accc.cli.agent.api", lambda server: nullcontext(client))
    shown = runner.invoke(app, ["jobs", "show", "job_1"])
    assert shown.exit_code == 0, shown.output
    assert "measured: minutes_on_kaggle=12.4\n" in shown.output
    assert shown.output.rstrip().endswith('on Kaggle:   File "run.py", line 7')


def test_characters_the_console_does_not_know_stop_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    printed = io.BytesIO()
    console = io.TextIOWrapper(printed, encoding="cp1252")  # what Windows uses for a pipe
    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr("accc.cli.app", lambda: typer.echo("90%|\u2588\u2588| Pip's caf\u00e9"))
    main()
    console.flush()
    assert printed.getvalue().decode("cp1252").strip() == "90%|??| Pip's caf\u00e9"


def test_parameters_from_the_command_line() -> None:
    values = _parse_params(
        ["width=64", "prompt=a fox in the snow", "seed=null", "loud=true", 'name="42"'],
        '{"height": 96, "width": 1}',
    )
    assert values == {
        "height": 96,
        "width": 64,
        "prompt": "a fox in the snow",
        "seed": None,
        "loud": True,
        "name": "42",
    }


def test_node_versions_are_read_for_the_dashboard_check() -> None:
    assert parse_node_version("v22.23.5\n") == (22, 23, 5)
    assert parse_node_version("v20.11.1") == (20, 11, 1)
    for text in ("", "v22.1", "node 22", "v22.x.1"):
        assert parse_node_version(text) is None
    assert (20, 11, 1) < MIN_NODE <= (22, 23, 5)


def test_doctor_reports_youtube(cli_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner.invoke(app, ["init"])
    plain = runner.invoke(app, ["doctor"])
    assert "[INFO] youtube" in plain.output and "docs/youtube-setup.md" in plain.output
    assert "credential-store" not in plain.output

    monkeypatch.setenv("ACCC_YOUTUBE_CLIENT_ID", "id.apps.googleusercontent.com")
    monkeypatch.setenv("ACCC_YOUTUBE_CLIENT_SECRET", "a-desktop-client-secret")
    monkeypatch.setattr("accc.cli.doctor.credential_store", lambda: "WinVaultKeyring")
    ready = runner.invoke(app, ["doctor"])
    assert "[  OK] youtube" in ready.output
    assert "[  OK] credential-store" in ready.output and "WinVaultKeyring" in ready.output
    assert "a-desktop-client-secret" not in ready.output
    monkeypatch.setattr("accc.cli.doctor.credential_store", lambda: None)
    missing = runner.invoke(app, ["doctor"])
    assert "[WARN] credential-store" in missing.output
