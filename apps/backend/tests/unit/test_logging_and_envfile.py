"""Secrets stay out of logs; `accc init` writes a complete, private .env."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from accc.cli.envfile import SECRET_KEYS, ensure_env_file
from accc.config import load_settings
from accc.logging_setup import RedactSecrets

REPO = Path(__file__).resolve().parents[4]


def _record(message: str, *args: object) -> logging.LogRecord:
    return logging.LogRecord("test", logging.INFO, __file__, 1, message, args, None)


def test_tokens_and_bearer_headers_are_redacted() -> None:
    record = _record("token=%s header=%s", "super-secret-token-value", "Bearer abc.def-123")
    RedactSecrets(["super-secret-token-value"]).filter(record)
    assert record.getMessage() == "token=[redacted] header=Bearer [redacted]"


def test_sign_in_codes_and_upload_sessions_are_redacted() -> None:
    # What uvicorn's access log and the HTTP client would otherwise print.
    access = _record(
        '%s - "%s %s HTTP/1.1" %d',
        "127.0.0.1:5000",
        "GET",
        "/?state=s3cr3t-state&code=4/0AbCdEf&scope=youtube",
        303,
    )
    RedactSecrets([]).filter(access)
    assert access.getMessage() == (
        '127.0.0.1:5000 - "GET /?state=[redacted]&code=[redacted]&scope=youtube HTTP/1.1" 303'
    )
    session = _record(
        "PUT https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=AbC-123"
    )
    RedactSecrets([]).filter(session)
    assert session.getMessage().endswith("uploadType=resumable&upload_id=[redacted]")


def test_short_values_are_not_treated_as_secrets() -> None:
    record = _record("abc def")
    RedactSecrets(["abc"]).filter(record)
    assert record.getMessage() == "abc def"


def _values(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if "=" in line and not line.startswith("#")]
    return dict(pairs)


def test_env_file_is_created_from_the_example(tmp_path: Path) -> None:
    shutil.copy(REPO / ".env.example", tmp_path / ".env.example")
    path, filled = ensure_env_file(tmp_path)
    assert sorted(filled) == sorted(SECRET_KEYS)
    values = _values(path)
    assert values["ACCC_PORT"] == "8000"
    assert len({values[key] for key in SECRET_KEYS}) == len(SECRET_KEYS)
    assert "ZERO-SPEND RULE" in path.read_text(encoding="utf-8")  # comments are kept
    assert load_settings(home=tmp_path).secret_problems() == []
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600


def test_existing_values_are_kept(tmp_path: Path) -> None:
    kept = "ACCC_SECRET_KEY=" + "k" * 40
    (tmp_path / ".env").write_text(kept + "\nACCC_AGENT_TOKEN=change-me\n", encoding="utf-8")
    path, filled = ensure_env_file(tmp_path)
    assert "ACCC_SECRET_KEY" not in filled
    assert sorted(filled) == ["ACCC_AGENT_TOKEN", "ACCC_OPERATOR_TOKEN", "ACCC_WORKER_TOKEN"]
    assert kept in path.read_text(encoding="utf-8").splitlines()
    before = path.read_text(encoding="utf-8")
    _, filled_again = ensure_env_file(tmp_path)
    assert filled_again == []
    assert path.read_text(encoding="utf-8") == before
