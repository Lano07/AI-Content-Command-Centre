"""Settings: secrets checks, path resolution and where values come from."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from accc.config import Settings, load_settings


def test_test_settings_have_no_secret_problems(settings: Settings) -> None:
    assert settings.secret_problems() == []


def test_missing_placeholder_and_short_secrets(make_settings: Callable[..., Settings]) -> None:
    problems = make_settings(
        secret_key=None, operator_token="change-me", agent_token="short"
    ).secret_problems()
    text = "\n".join(problems)
    assert "ACCC_SECRET_KEY is not set" in text
    assert "ACCC_OPERATOR_TOKEN is not set" in text
    assert "ACCC_AGENT_TOKEN is shorter than 32 characters" in text


def test_role_tokens_must_differ(make_settings: Callable[..., Settings]) -> None:
    same = "s" * 40
    problems = make_settings(agent_token=same, worker_token=same).secret_problems()
    assert "operator, agent and worker tokens must all be different" in problems


def test_paths_resolve_against_home(make_settings: Callable[..., Settings], home: Path) -> None:
    settings = make_settings(data_dir="data")
    assert settings.data_path == home / "data"
    assert settings.media_path == home / "data" / "media"
    assert settings.staging_path == home / "data" / "staging"
    assert settings.backups_path == home / "data" / "backups"
    assert settings.config_path == home / "config"
    assert settings.workflows_path == home / "workflows"
    assert settings.env_file == home / ".env"
    assert settings.sqlalchemy_url == f"sqlite:///{(home / 'data' / 'accc.db').as_posix()}"
    elsewhere = home.parent / "elsewhere"
    assert make_settings(data_dir=elsewhere).data_path == elsewhere
    assert make_settings(database_url="sqlite:///x.db").sqlalchemy_url == "sqlite:///x.db"


def test_loopback_detection(make_settings: Callable[..., Settings]) -> None:
    assert make_settings().is_loopback
    assert make_settings(host=" localhost ").is_loopback
    assert not make_settings(host="0.0.0.0").is_loopback  # noqa: S104


def test_env_file_and_environment(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (home / ".env").write_text("ACCC_PORT=8123\nACCC_LEASE_SECONDS=30\n", encoding="utf-8")
    monkeypatch.setenv("ACCC_LEASE_SECONDS", "45")
    settings = load_settings(home=home)
    assert settings.port == 8123  # from .env
    assert settings.lease_seconds == 45  # the environment wins over .env


def test_invalid_values_are_refused(home: Path) -> None:
    with pytest.raises(ValidationError):
        load_settings(home=home, port=0)
    with pytest.raises(ValidationError):
        load_settings(home=home, environment="staging")
    with pytest.raises(ValidationError):
        load_settings(home=home, lease_seconds=5)


def test_ensure_directories(settings: Settings) -> None:
    settings.ensure_directories()
    for path in (
        settings.data_path,
        settings.media_path,
        settings.staging_path,
        settings.backups_path,
    ):
        assert path.is_dir()
