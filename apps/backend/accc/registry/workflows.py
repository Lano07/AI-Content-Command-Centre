"""Workflow definitions: ``workflows/**/*.json``.

A workflow is an immutable recipe: once ``key`` + ``version`` is registered, its
content may never change (only its ``status``). To change a workflow, copy the
file and increase ``version``. Jobs record exactly which version they ran.

Each file holds one JSON object::

    {
      "key": "mock.placeholder-image", "version": 1,
      "name": "...", "description": "...",
      "engine": "mock", "capability": "image",
      "model": "mock-placeholder",            # optional, must exist in providers.toml
      "providers": ["mock"],                  # providers allowed to run it
      "parameters": { JSON Schema, type object, additionalProperties false },
      "inputs": [{"role": "images", "media_types": ["image/png"], "min_count": 1, "max_count": 20}],
                                              # optional: approved files from earlier jobs
      "outputs": [{"role": "image", "media_types": ["image/png"], "min_count": 1, "max_count": 1}],
      "limits": {"max_runtime_seconds": 300, "max_output_bytes": 52428800},
      "engine_config": {}                     # engine-specific (e.g. a ComfyUI graph in M3)
    }
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from accc.domain.enums import Capability, WorkflowStatus
from accc.domain.files import MEDIA_TYPES
from accc.registry import RegistryError, canonical_checksum

#: Engines this version can run: the mock engine (M1), Kokoro narration and FFmpeg
#: rendering on the local CPU (M2), and diffusers image models on a free cloud GPU (M3).
SUPPORTED_ENGINES = frozenset({"mock", "kokoro", "ffmpeg", "diffusers"})

MAX_RUNTIME_SECONDS = 12 * 3600
MAX_OUTPUT_BYTES = 2 * 1024 * 1024 * 1024


class OutputRuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    media_types: list[str] = Field(min_length=1)
    min_count: int = Field(default=1, ge=0, le=100)
    max_count: int = Field(default=1, ge=1, le=100)

    @field_validator("media_types")
    @classmethod
    def _known_media_types(cls, value: list[str]) -> list[str]:
        unknown = [m for m in value if m not in MEDIA_TYPES]
        if unknown:
            raise ValueError(f"unsupported media types: {', '.join(unknown)}")
        return value

    @model_validator(mode="after")
    def _counts(self) -> OutputRuleSpec:
        if self.min_count > self.max_count:
            raise ValueError("min_count must not exceed max_count")
        return self


class InputRuleSpec(OutputRuleSpec):
    """Which files a job may take as input for one role (approved assets of its project)."""


class LimitsSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_runtime_seconds: int = Field(ge=1, le=MAX_RUNTIME_SECONDS)
    max_output_bytes: int = Field(ge=1, le=MAX_OUTPUT_BYTES)


class WorkflowSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    key: str = Field(pattern=r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$", max_length=80)
    version: int = Field(ge=1, le=100_000)
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    engine: str
    capability: Capability
    model: str | None = None
    providers: list[str] = Field(min_length=1)
    status: WorkflowStatus = WorkflowStatus.ACTIVE
    parameters: dict[str, Any]
    inputs: list[InputRuleSpec] = Field(default_factory=list)
    outputs: list[OutputRuleSpec] = Field(min_length=1)
    limits: LimitsSpec
    engine_config: dict[str, Any] = Field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.key}@{self.version}"

    @field_validator("engine")
    @classmethod
    def _supported_engine(cls, value: str) -> str:
        if value not in SUPPORTED_ENGINES:
            raise ValueError(
                f"engine '{value}' is not supported yet (supported: "
                f"{', '.join(sorted(SUPPORTED_ENGINES))})"
            )
        return value

    @field_validator("parameters")
    @classmethod
    def _valid_parameter_schema(cls, schema: dict[str, Any]) -> dict[str, Any]:
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as error:
            raise ValueError(f"parameters is not a valid JSON Schema: {error.message}") from None
        if schema.get("type") != "object":
            raise ValueError("parameters schema must have type 'object'")
        if schema.get("additionalProperties") is not False:
            raise ValueError("parameters schema must set additionalProperties to false")
        return schema

    @model_validator(mode="after")
    def _unique_roles(self) -> WorkflowSpec:
        for label, rules in (("output", self.outputs), ("input", self.inputs)):
            roles = [r.role for r in rules]
            if len(roles) != len(set(roles)):
                raise ValueError(f"{label} roles must be unique")
        return self

    def checksum(self) -> str:
        """Content checksum. ``status`` is excluded: it may change without a new version.

        ``inputs`` is left out while it is empty, so workflows registered before input
        rules existed keep their checksum (and stay immutable).
        """
        exclude = {"status"} if self.inputs else {"status", "inputs"}
        return canonical_checksum(self.model_dump(mode="json", exclude=exclude))


@dataclass(frozen=True)
class LoadedWorkflow:
    spec: WorkflowSpec
    source_path: str  # relative to the project home, forward slashes


def load_workflows(directory: Path, home: Path) -> list[LoadedWorkflow]:
    """Load and validate every workflow file. Raises ``RegistryError`` listing all problems."""
    if not directory.is_dir():
        raise RegistryError(f"workflow folder not found: {directory}")
    loaded: list[LoadedWorkflow] = []
    errors: list[str] = []
    seen: dict[str, str] = {}
    for path in sorted(directory.rglob("*.json")):
        try:
            relative = path.relative_to(home).as_posix()
        except ValueError:
            relative = path.as_posix()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            spec = WorkflowSpec.model_validate(data)
        except json.JSONDecodeError as error:
            errors.append(f"{relative}: invalid JSON: {error}")
            continue
        except ValidationError as error:
            errors.append(f"{relative}: {error}")
            continue
        if spec.id in seen:
            errors.append(f"{relative}: workflow {spec.id} is also defined in {seen[spec.id]}")
            continue
        seen[spec.id] = relative
        loaded.append(LoadedWorkflow(spec=spec, source_path=relative))
    if errors:
        raise RegistryError("invalid workflow files:\n" + "\n".join(errors))
    return loaded


class ParameterError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def _is_list(definition: Any) -> bool:
    kind = definition.get("type") if isinstance(definition, dict) else None
    return kind == "array" or (isinstance(kind, list) and "array" in kind)


def prepare_parameters(schema: dict[str, Any], parameters: dict[str, Any]) -> dict[str, Any]:
    """Fill in top-level defaults, then validate against the workflow's JSON Schema.

    A single text value for a list parameter counts as a one-item list, so a client can
    send one scene without wrapping it in a JSON list.
    """
    prepared = copy.deepcopy(parameters)
    for name, definition in (schema.get("properties") or {}).items():
        if name not in prepared and isinstance(definition, dict) and "default" in definition:
            prepared[name] = copy.deepcopy(definition["default"])
        elif isinstance(prepared.get(name), str) and _is_list(definition):
            prepared[name] = [prepared[name]]
    validator = Draft202012Validator(schema)
    problems = []
    for error in sorted(validator.iter_errors(prepared), key=lambda e: list(e.path)):
        location = ".".join(str(p) for p in error.path) or "(parameters)"
        problems.append(f"{location}: {error.message}")
    if problems:
        raise ParameterError(problems)
    return prepared
