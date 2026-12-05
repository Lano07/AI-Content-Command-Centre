"""Logging with secret redaction: tokens never reach log files or the console."""

from __future__ import annotations

import logging
import re

from accc.config import Settings

_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")
# Google's one-time sign-in code and state (in the callback's address) and a resumable upload's
# session id (it works like a password for that upload) are kept out of logs too.
_QUERY_SECRETS = re.compile(r"(?i)([?&](?:code|state|upload_id)=)[^&\s\"']+")


class RedactSecrets(logging.Filter):
    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self.secrets = [s for s in secrets if len(s) >= 8]

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        redacted = _QUERY_SECRETS.sub(r"\1[redacted]", _BEARER.sub(r"\1[redacted]", message))
        for secret in self.secrets:
            redacted = redacted.replace(secret, "[redacted]")
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging(settings: Settings, level: str = "INFO") -> None:
    secrets = [
        s.get_secret_value()
        for s in (
            settings.secret_key,
            settings.operator_token,
            settings.agent_token,
            settings.worker_token,
            settings.youtube_client_secret,
        )
        if s is not None
    ]
    handler = logging.StreamHandler()
    handler.addFilter(RedactSecrets(secrets))
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    # The HTTP client logs every request's address at INFO; only its warnings are useful here.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
