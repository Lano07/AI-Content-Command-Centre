"""Job manifest format (protocol ``accc.job/1``).

A *job manifest* is everything a worker needs to run one job: which workflow,
which parameters, what outputs are allowed, and the lease that proves the job is
currently assigned to this worker.

The command centre's Pydantic schemas (``accc.schemas.worker``) are the
authoritative definition; this module parses the same JSON with the standard
library so the worker has no dependencies. A contract test in ``tests/`` checks
both sides agree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from accc_worker import PROTOCOL
from accc_worker.errors import ProtocolError

# A job may only write files with simple, portable names (also safe on Windows).
SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _require(data: dict[str, Any], key: str, kind: type | tuple[type, ...]) -> Any:
    if key not in data:
        raise ProtocolError(f"manifest is missing '{key}'")
    value = data[key]
    if not isinstance(value, kind):
        raise ProtocolError(f"manifest field '{key}' has the wrong type")
    return value


@dataclass(frozen=True)
class Lease:
    token: str
    expires_at: str
    heartbeat_interval_seconds: float

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Lease:
        return cls(
            token=_require(data, "token", str),
            expires_at=_require(data, "expires_at", str),
            heartbeat_interval_seconds=float(
                _require(data, "heartbeat_interval_seconds", (int, float))
            ),
        )


@dataclass(frozen=True)
class WorkflowRef:
    id: str
    key: str
    version: int
    engine: str
    checksum: str
    engine_config: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WorkflowRef:
        return cls(
            id=_require(data, "id", str),
            key=_require(data, "key", str),
            version=int(_require(data, "version", int)),
            engine=_require(data, "engine", str),
            checksum=_require(data, "checksum", str),
            engine_config=dict(data.get("engine_config") or {}),
        )


@dataclass(frozen=True)
class OutputRule:
    """What a job is allowed to return for one output role."""

    role: str
    media_types: tuple[str, ...]
    min_count: int = 1
    max_count: int = 1

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OutputRule:
        media_types = _require(data, "media_types", list)
        return cls(
            role=_require(data, "role", str),
            media_types=tuple(str(m) for m in media_types),
            min_count=int(data.get("min_count", 1)),
            max_count=int(data.get("max_count", 1)),
        )


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class InputRef:
    """An input file the worker downloads before running the job."""

    role: str
    asset_id: str
    filename: str
    media_type: str
    size: int
    sha256: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InputRef:
        if not isinstance(data, dict):
            raise ProtocolError("each manifest input must be an object")
        ref = cls(
            role=_require(data, "role", str),
            asset_id=_require(data, "asset_id", str),
            filename=_require(data, "filename", str),
            media_type=_require(data, "media_type", str),
            size=int(_require(data, "size", int)),
            sha256=_require(data, "sha256", str),
        )
        if not SAFE_FILENAME.match(ref.filename):
            raise ProtocolError(f"input filename '{ref.filename}' is not allowed")
        if not SAFE_FILENAME.match(ref.asset_id):
            raise ProtocolError(f"input asset id '{ref.asset_id}' is not allowed")
        if not _SHA256.match(ref.sha256):
            raise ProtocolError(f"input '{ref.filename}' has an invalid sha256")
        return ref


@dataclass(frozen=True)
class Limits:
    max_runtime_seconds: float
    max_output_bytes: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Limits:
        return cls(
            max_runtime_seconds=float(_require(data, "max_runtime_seconds", (int, float))),
            max_output_bytes=int(_require(data, "max_output_bytes", int)),
        )


@dataclass(frozen=True)
class JobManifest:
    protocol: str
    job_id: str
    attempt: int
    provider_id: str
    capability: str
    lease: Lease
    workflow: WorkflowRef
    parameters: dict[str, Any]
    inputs: tuple[InputRef, ...]
    outputs: tuple[OutputRule, ...]
    limits: Limits

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobManifest:
        if not isinstance(data, dict):
            raise ProtocolError("manifest must be a JSON object")
        protocol = _require(data, "protocol", str)
        if protocol != PROTOCOL:
            raise ProtocolError(
                f"unsupported protocol '{protocol}' (this worker speaks {PROTOCOL})"
            )
        return cls(
            protocol=protocol,
            job_id=_require(data, "job_id", str),
            attempt=int(_require(data, "attempt", int)),
            provider_id=_require(data, "provider_id", str),
            capability=_require(data, "capability", str),
            lease=Lease.from_dict(_require(data, "lease", dict)),
            workflow=WorkflowRef.from_dict(_require(data, "workflow", dict)),
            parameters=dict(_require(data, "parameters", dict)),
            inputs=tuple(InputRef.from_dict(i) for i in data.get("inputs") or ()),
            outputs=tuple(OutputRule.from_dict(o) for o in _require(data, "outputs", list)),
            limits=Limits.from_dict(_require(data, "limits", dict)),
        )

    def rule_for(self, role: str) -> OutputRule | None:
        for rule in self.outputs:
            if rule.role == role:
                return rule
        return None


@dataclass(frozen=True)
class ProducedFile:
    """A file a handler created in its work directory."""

    path: Any  # pathlib.Path; typed loosely to keep this module import-light
    role: str
    media_type: str
    metadata: dict[str, Any] = field(default_factory=dict)


def check_outputs(manifest: JobManifest, files: list[ProducedFile], sizes: dict[str, int]) -> None:
    """Check produced files against the manifest's output rules before uploading.

    Raises ``ProtocolError`` with a clear message when the handler produced
    something the command centre would reject anyway.
    """
    counts: dict[str, int] = {}
    names: set[str] = set()
    total = 0
    for produced in files:
        name = produced.path.name
        if not SAFE_FILENAME.match(name):
            raise ProtocolError(f"output filename '{name}' is not allowed")
        if name in names:
            raise ProtocolError(f"output filename '{name}' is used twice")
        names.add(name)
        rule = manifest.rule_for(produced.role)
        if rule is None:
            raise ProtocolError(f"output role '{produced.role}' is not allowed by the workflow")
        if produced.media_type not in rule.media_types:
            raise ProtocolError(
                f"output '{name}' has media type '{produced.media_type}', "
                f"allowed for role '{produced.role}': {', '.join(rule.media_types)}"
            )
        counts[produced.role] = counts.get(produced.role, 0) + 1
        total += sizes[name]
    for rule in manifest.outputs:
        count = counts.get(rule.role, 0)
        if not rule.min_count <= count <= rule.max_count:
            raise ProtocolError(
                f"role '{rule.role}' needs {rule.min_count}-{rule.max_count} file(s), got {count}"
            )
    if total > manifest.limits.max_output_bytes:
        raise ProtocolError(
            f"outputs total {total} bytes, limit is {manifest.limits.max_output_bytes} bytes"
        )
