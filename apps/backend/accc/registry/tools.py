"""Tool downloads: ``config/tools.toml``.

Model files the local CPU worker needs, with where they come from, their size,
SHA-256 and licence. ``uv run accc tools install`` downloads them and refuses any
file whose checksum differs.
"""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from accc.registry import RegistryError
from accc.registry.providers import REGISTRY_ID


class DownloadSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=REGISTRY_ID)
    tool: str = Field(pattern=r"^[a-z0-9-]{1,32}$")
    file: str = Field(min_length=1, max_length=200, description="Path under the models folder")
    url: str = Field(pattern=r"^https://", max_length=500)
    size: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    licence: str = Field(min_length=1)
    source: str = Field(min_length=1)
    verified_on: date

    @field_validator("file")
    @classmethod
    def _relative(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
            raise ValueError("file must be a relative path inside the models folder")
        return value


class ToolsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    downloads: list[DownloadSpec] = Field(default_factory=list)

    def for_tool(self, tool: str) -> list[DownloadSpec]:
        return [d for d in self.downloads if d.tool == tool]


def load_tools_config(path: Path) -> ToolsConfig:
    if not path.is_file():
        raise RegistryError(f"tool downloads file not found: {path}")
    try:
        config = ToolsConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except tomllib.TOMLDecodeError as error:
        raise RegistryError(f"{path.name}: invalid TOML: {error}") from None
    except ValidationError as error:
        raise RegistryError(f"{path.name}: {error}") from None
    ids = [d.id for d in config.downloads]
    if len(ids) != len(set(ids)):
        raise RegistryError(f"{path.name}: a download id is defined twice")
    return config
