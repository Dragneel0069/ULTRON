"""Immutable strategy manifest schema and index verification models."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from ultron_common.enums import RegistryState, Timeframe
from ultron_common.time_utils import ensure_utc, now_utc


class StrategyManifest(BaseModel):
    """Signed/checksummed strategy manifest eligible for Core deployment after human approval."""

    version_id: str
    strategy_id: str
    version: str
    state: RegistryState
    symbols: list[str] = Field(default_factory=list)
    timeframes: list[Timeframe] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    config_sha256: str
    deployment_verified: bool = Field(default=False, strict=True)
    deployment_digest: str | None = None
    approved_by: str | None = None
    approved_at_utc: datetime | None = None
    notes: str = ""

    def compute_config_sha256(self) -> str:
        canonical = json.dumps(
            {
                "strategy_id": self.strategy_id,
                "version": self.version,
                "symbols": sorted(self.symbols),
                "timeframes": sorted(tf.value for tf in self.timeframes),
                "params": self.params,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def compute_deployment_digest(self) -> str:
        payload = self.model_dump(mode="json", exclude={"deployment_digest"})
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def verify_integrity(self) -> bool:
        if self.deployment_verified and self.compute_deployment_digest() != self.deployment_digest:
            return False
        return self.compute_config_sha256() == self.config_sha256


class ManifestIndexReport(BaseModel):
    """Truthful report of recoverable approved strategy manifests on disk."""

    schema_version: int = 1
    index_path: str
    index_exists: bool
    live_champion_version_id: str | None = None
    approved_manifests: list[StrategyManifest] = Field(default_factory=list)
    approved_count: int = 0
    has_live_champion: bool = False
    integrity_errors: list[str] = Field(default_factory=list)
    notes: str = ""
    checked_at_utc: datetime = Field(default_factory=now_utc)

    @property
    def is_live_eligible(self) -> bool:
        return self.approved_count > 0 and self.has_live_champion and not self.integrity_errors

    def model_post_init(self, __context: Any) -> None:
        ensure_utc(self.checked_at_utc)
