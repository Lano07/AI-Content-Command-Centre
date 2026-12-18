"""Settings, read from environment variables and the local `.env` file.

Every setting has the prefix ``ACCC_`` (for example ``ACCC_PORT=8000``).
Relative paths are resolved against the project home: the repository root when
running from a checkout, or ``ACCC_HOME`` if set.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
PLACEHOLDER_SECRET = "change-me"  # noqa: S105 - the value .env.example ships with
MIN_SECRET_LENGTH = 32


def detect_home() -> Path:
    """Find the project home (where `config/`, `workflows/` and `.env` live)."""
    override = os.environ.get("ACCC_HOME")
    if override:
        return Path(override).expanduser().resolve()
    # accc/config.py -> accc -> backend -> apps -> repository root
    checkout = Path(__file__).resolve().parents[3]
    if (checkout / "config").is_dir() and (checkout / "workflows").is_dir():
        return checkout
    return Path.cwd().resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ACCC_",
        env_file=None,  # set per instance in load_settings()
        extra="ignore",
        validate_default=True,
    )

    environment: Literal["development", "production", "test"] = "development"
    home: Path = Field(default_factory=detect_home)

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    allow_remote_bind: bool = False
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost", "[::1]"])

    data_dir: Path = Path("data")
    database_url: str | None = None
    config_dir: Path = Path("config")
    workflows_dir: Path = Path("workflows")
    dashboard_dist: Path = Path("apps/dashboard/dist")
    tools_dir: Path = Path("tools")  # isolated tool environments (tools/kokoro)
    models_dir: Path | None = None  # downloaded model files; default <data>/models
    kaggle_username: str | None = None  # your Kaggle username (not a secret) for cloud GPU jobs
    # YouTube (Milestone 6): your own Google Cloud OAuth client of type "Desktop app".
    youtube_client_id: str | None = None
    youtube_client_secret: SecretStr | None = None
    # VODPulseClips (Milestone 7): the folder where it saves finished clips. Read only: the
    # command centre lists and copies clips from it, and never writes, moves or deletes there.
    clips_folder: Path | None = None
    clips_settle_seconds: int = Field(default=60, ge=0, le=3600)  # younger files: still writing

    secret_key: SecretStr | None = None
    operator_token: SecretStr | None = None
    agent_token: SecretStr | None = None
    worker_token: SecretStr | None = None

    session_hours: int = Field(default=12, ge=1, le=24 * 30)
    lease_seconds: int = Field(default=120, ge=10, le=3600)
    heartbeat_interval_seconds: int = Field(default=15, ge=1, le=600)
    lease_sweep_seconds: int = Field(default=20, ge=1, le=600)
    max_job_attempts: int = Field(default=3, ge=1, le=10)
    provider_verification_max_age_days: int = Field(default=180, ge=1, le=730)
    max_upload_bytes: int = Field(default=512 * 1024 * 1024, ge=1024)
    upload_poll_seconds: int = Field(default=3, ge=1, le=600)  # how often queued uploads start

    @field_validator("host")
    @classmethod
    def _strip_host(cls, value: str) -> str:
        return value.strip()

    @field_validator("clips_folder", mode="before")
    @classmethod
    def _blank_folder(cls, value: object) -> object:
        # An empty ACCC_CLIPS_FOLDER= line means "not set", not the current folder.
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    # -- resolved paths ------------------------------------------------------
    def _resolve(self, path: Path) -> Path:
        return path if path.is_absolute() else (self.home / path)

    @property
    def data_path(self) -> Path:
        return self._resolve(self.data_dir)

    @property
    def media_path(self) -> Path:
        return self.data_path / "media"

    @property
    def clips_path(self) -> Path | None:
        """The clips folder (``ACCC_CLIPS_FOLDER``), or None when it is not set."""
        if self.clips_folder is None:
            return None
        return self._resolve(self.clips_folder.expanduser())

    @property
    def staging_path(self) -> Path:
        return self.data_path / "staging"

    @property
    def backups_path(self) -> Path:
        return self.data_path / "backups"

    @property
    def models_path(self) -> Path:
        return self._resolve(self.models_dir) if self.models_dir else self.data_path / "models"

    @property
    def tools_path(self) -> Path:
        return self._resolve(self.tools_dir)

    @property
    def config_path(self) -> Path:
        return self._resolve(self.config_dir)

    @property
    def workflows_path(self) -> Path:
        return self._resolve(self.workflows_dir)

    @property
    def dashboard_path(self) -> Path:
        return self._resolve(self.dashboard_dist)

    @property
    def env_file(self) -> Path:
        return self.home / ".env"

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_path / 'accc.db').as_posix()}"

    @property
    def is_loopback(self) -> bool:
        return self.host in LOOPBACK_HOSTS

    @property
    def youtube_configured(self) -> bool:
        secret = self.youtube_client_secret.get_secret_value() if self.youtube_client_secret else ""
        return bool(self.youtube_client_id and secret and secret != PLACEHOLDER_SECRET)

    @property
    def youtube_redirect_uri(self) -> str:
        """Where Google sends the browser after sign-in: the loopback form Google documents
        for desktop apps. It reaches this server whatever ``host`` it binds to locally."""
        return f"http://127.0.0.1:{self.port}"

    # -- secrets ---------------------------------------------------------------
    def secret_problems(self) -> list[str]:
        """Return human-readable problems with the configured secrets (empty = fine)."""
        problems = []
        values = {}
        for name in ("secret_key", "operator_token", "agent_token", "worker_token"):
            secret: SecretStr | None = getattr(self, name)
            value = secret.get_secret_value() if secret else ""
            env_name = f"ACCC_{name.upper()}"
            if not value or value == PLACEHOLDER_SECRET:
                problems.append(f"{env_name} is not set (run `accc init`)")
            elif len(value) < MIN_SECRET_LENGTH:
                problems.append(f"{env_name} is shorter than {MIN_SECRET_LENGTH} characters")
            values[name] = value
        tokens = [
            values[n] for n in ("operator_token", "agent_token", "worker_token") if values.get(n)
        ]
        if len(tokens) != len(set(tokens)):
            problems.append("operator, agent and worker tokens must all be different")
        return problems

    def ensure_directories(self) -> None:
        for path in (self.data_path, self.media_path, self.staging_path, self.backups_path):
            path.mkdir(parents=True, exist_ok=True)


def load_settings(**overrides: object) -> Settings:
    """Load settings from the environment and `<home>/.env`."""
    home = Path(str(overrides.get("home") or detect_home()))
    env_file = home / ".env"
    settings = Settings(
        _env_file=env_file if env_file.is_file() else None,  # type: ignore[call-arg]
        **overrides,
    )
    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
