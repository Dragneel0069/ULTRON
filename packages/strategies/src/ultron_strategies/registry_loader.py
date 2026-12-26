"""Approved strategy manifest loader checking data/registry/manifest_index.json truthfully."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from ultron_common.enums import RegistryState
from ultron_common.time_utils import now_utc
from ultron_strategies.manifest import ManifestIndexReport, StrategyManifest


class ApprovedManifestLoader:
    """Inspects data/registry/manifest_index.json without ever fabricating historical approval."""

    def __init__(self, index_path: str | Path = "data/registry/manifest_index.json") -> None:
        self.index_path = Path(index_path)

    def load(self) -> ManifestIndexReport:
        checked_at = now_utc()
        if not self.index_path.exists():
            return ManifestIndexReport(
                index_path=str(self.index_path),
                index_exists=False,
                live_champion_version_id=None,
                approved_manifests=[],
                approved_count=0,
                has_live_champion=False,
                notes=(
                    "No strategy manifest index found on disk; zero live-approved strategies exist. "
                    "All 10 candidate strategies remain RESEARCH_ONLY."
                ),
                checked_at_utc=checked_at,
            )

        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return ManifestIndexReport(
                index_path=str(self.index_path),
                index_exists=True,
                live_champion_version_id=None,
                approved_manifests=[],
                approved_count=0,
                has_live_champion=False,
                integrity_errors=[f"Failed to parse manifest index: {exc}"],
                notes="Manifest index unreadable; zero live-approved strategies available.",
                checked_at_utc=checked_at,
            )

        if not isinstance(raw, dict):
            return ManifestIndexReport(
                index_path=str(self.index_path),
                index_exists=True,
                integrity_errors=["Manifest index root must be a JSON object"],
                notes="Invalid manifest index format; zero approved strategies.",
                checked_at_utc=checked_at,
            )

        raw_manifests = raw.get("approved_manifests", [])
        live_champion_id = raw.get("live_champion_version_id")
        approved: list[StrategyManifest] = []
        errors: list[str] = []

        if isinstance(raw_manifests, list):
            for idx, item in enumerate(raw_manifests):
                try:
                    manifest = StrategyManifest.model_validate(item)
                except ValidationError as exc:
                    errors.append(f"Manifest entry #{idx} invalid schema: {exc}")
                    continue
                if manifest.state not in (RegistryState.APPROVED, RegistryState.LIVE_CHAMPION):
                    errors.append(
                        f"Manifest {manifest.version_id} has non-approved state {manifest.state.value}"
                    )
                    continue
                if not manifest.verify_integrity():
                    errors.append(
                        f"Manifest {manifest.version_id} failed SHA-256 config integrity check"
                    )
                    continue
                approved.append(manifest)
        else:
            errors.append("approved_manifests must be a JSON list")

        has_champion = bool(
            live_champion_id
            and any(
                m.version_id == live_champion_id and m.state == RegistryState.LIVE_CHAMPION
                for m in approved
            )
        )
        if live_champion_id and not has_champion:
            errors.append(
                f"live_champion_version_id '{live_champion_id}' not found among verified LIVE_CHAMPION manifests"
            )

        note = str(raw.get("notes", ""))
        if not approved and not note:
            note = "Zero live-approved strategy manifests registered."

        return ManifestIndexReport(
            schema_version=int(raw.get("schema_version", 1)),
            index_path=str(self.index_path),
            index_exists=True,
            live_champion_version_id=live_champion_id if has_champion else None,
            approved_manifests=approved,
            approved_count=len(approved),
            has_live_champion=has_champion,
            integrity_errors=errors,
            notes=note,
            checked_at_utc=checked_at,
        )
