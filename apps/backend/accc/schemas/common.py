from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

MAX_JSON_FIELD_CHARS = 20_000


class Schema(BaseModel):
    """Base for request bodies: unknown fields are rejected, strings are stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Out(BaseModel):
    """Base for responses built from ORM objects."""

    model_config = ConfigDict(from_attributes=True)


def limit_json_size(value: dict[str, Any], *, limit: int = MAX_JSON_FIELD_CHARS) -> dict[str, Any]:
    if len(json.dumps(value, default=str)) > limit:
        raise ValueError(f"must be at most {limit} characters of JSON")
    return value


class Problem(BaseModel):
    """Error body: ``{"detail": {"code": ..., "message": ...}}``."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    detail: Problem
