"""Versioned source catalogue and deny-by-default rights gate."""

from __future__ import annotations

import hashlib
import tomllib
from datetime import date
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class RightsStatus(StrEnum):
    APPROVED = "approved"
    METADATA_ONLY = "metadata_only"
    REVIEW_REQUIRED = "review_required"
    REJECTED = "rejected"


class Use(StrEnum):
    LOCAL_RESEARCH = "local_research"
    DERIVED_MODEL_TRAINING = "derived_model_training"
    REDISTRIBUTED_SAMPLE = "redistributed_sample"
    HOSTED_PRODUCTION = "hosted_production"
    CROSS_TENANT_POOLING = "cross_tenant_pooling"


CLEARED = frozenset({RightsStatus.APPROVED, RightsStatus.METADATA_ONLY})
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class RightsError(PermissionError):
    """Raised whenever an operation is not covered by a source's recorded rights."""


class Capabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")
    has_confirmed_finish: bool = False
    has_real_tool_spans: bool = False
    has_retries: bool = False
    has_explicit_dependencies: bool = False


class Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: str
    uri: str
    revision: str
    path: str
    sha256: Sha256
    bytes: int = Field(gt=0)
    hash_evidence: str
    compression: str = "none"


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+$")]
    title: str
    source_kind: str
    source_uri: str
    licence: str
    licence_evidence: str
    rights_status: RightsStatus
    approved_uses: list[Use] = Field(default_factory=list)
    rights_reviewed_by: str | None = None
    rights_reviewed_at: date | None = None
    rights_notes: str = ""
    attribution: str
    citation: str | None = None
    parser: str | None = None
    capabilities: Capabilities = Field(default_factory=Capabilities)
    known_limitations: list[str] = Field(default_factory=list)
    artifacts: list[Artifact] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rights_consistent(self) -> Source:
        if self.rights_status in CLEARED:
            if not (self.rights_reviewed_by and self.rights_reviewed_at):
                raise ValueError(f"{self.source_id}: cleared source needs reviewer and date")
            if self.licence == "unknown":
                raise ValueError(f"{self.source_id}: cannot clear a source with unknown licence")
        elif self.approved_uses:
            raise ValueError(f"{self.source_id}: uncleared source cannot list approved uses")
        return self

    def allows(self, use: Use) -> bool:
        return self.rights_status in CLEARED and use in self.approved_uses

    def require(self, use: Use) -> None:
        if not self.allows(use):
            raise RightsError(
                f"source {self.source_id!r} (rights_status={self.rights_status.value}) "
                f"is not approved for {use.value}"
            )

    def artifact(self, artifact_id: str) -> Artifact:
        for a in self.artifacts:
            if a.artifact_id == artifact_id:
                return a
        raise KeyError(f"{self.source_id}: no pinned artifact {artifact_id!r}")

    def rights_digest(self) -> str:
        """Hash of the rights decision; changes whenever status/uses/review change."""
        payload = f"{self.rights_status}|{sorted(self.approved_uses)}|{self.rights_reviewed_at}"
        return hashlib.sha256(payload.encode()).hexdigest()


class Catalogue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    catalogue_version: int
    sources: list[Source]

    @model_validator(mode="after")
    def _unique(self) -> Catalogue:
        ids = [s.source_id for s in self.sources]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate source_id in catalogue")
        return self

    def get(self, source_id: str) -> Source:
        for s in self.sources:
            if s.source_id == source_id:
                return s
        raise KeyError(f"unknown source {source_id!r}")

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


def load_catalogue(path: Path | None = None) -> Catalogue:
    if path is None:
        raw: dict[str, Any] = tomllib.loads(
            resources.files("eta_data_sources").joinpath("catalogue.toml").read_text()
        )
    else:
        raw = tomllib.loads(path.read_text())
    return Catalogue.model_validate(raw)
