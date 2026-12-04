"""Provider and model registry file: ``config/providers.toml``."""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from accc.domain.enums import (
    Capability,
    CommercialUse,
    CostClass,
    Execution,
    IntegrationStatus,
    ProviderKind,
    TransportKind,
)
from accc.registry import RegistryError, canonical_checksum

REGISTRY_ID = r"^[a-z0-9][a-z0-9.-]{1,62}$"


class ProviderSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    id: str = Field(pattern=REGISTRY_ID)
    name: str = Field(min_length=1, max_length=120)
    kind: ProviderKind
    execution: Execution
    transport: TransportKind
    cost_class: CostClass
    integration_status: IntegrationStatus
    capabilities: list[Capability] = Field(default_factory=list)
    source: str = ""
    terms_url: str = ""
    verified_on: date | None = None
    quota_notes: str = ""
    notes: str = ""

    def facts(self) -> dict[str, object]:
        """The fields the spend policy depends on. Changing any of them needs a review."""
        return {
            "kind": self.kind,
            "execution": self.execution,
            "transport": self.transport,
            "cost_class": self.cost_class,
            "integration_status": self.integration_status,
            "capabilities": sorted(self.capabilities),
            "source": self.source,
            "terms_url": self.terms_url,
            "verified_on": self.verified_on.isoformat() if self.verified_on else None,
        }

    def facts_checksum(self) -> str:
        return canonical_checksum(self.facts())


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    id: str = Field(pattern=REGISTRY_ID)
    name: str = Field(min_length=1, max_length=120)
    capability: Capability
    code_licence: str = ""
    weights_licence: str = ""
    commercial_use: CommercialUse = CommercialUse.UNKNOWN
    licence_url: str = ""
    source_url: str = ""
    verified_on: date | None = None
    notes: str = ""


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    providers: list[ProviderSpec]
    models: list[ModelSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> ProviderConfig:
        for label, items in (("provider", self.providers), ("model", self.models)):
            seen: set[str] = set()
            for item in items:
                if item.id in seen:
                    raise ValueError(f"{label} id '{item.id}' is defined twice")
                seen.add(item.id)
        return self

    def provider(self, provider_id: str) -> ProviderSpec | None:
        return next((p for p in self.providers if p.id == provider_id), None)

    def model(self, model_id: str) -> ModelSpec | None:
        return next((m for m in self.models if m.id == model_id), None)


def load_provider_config(path: Path) -> ProviderConfig:
    if not path.is_file():
        raise RegistryError(f"provider registry not found: {path}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return ProviderConfig.model_validate(data)
    except tomllib.TOMLDecodeError as error:
        raise RegistryError(f"{path.name}: invalid TOML: {error}") from None
    except ValidationError as error:
        raise RegistryError(f"{path.name}: {error}") from None
