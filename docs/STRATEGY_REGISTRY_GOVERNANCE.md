# STRATEGY_REGISTRY_GOVERNANCE.md — 12-State Champion–Challenger Lifecycle

`packages/lab_engine/src/ultron_lab_engine/registry.py` (`StrategyRegistry`) and `packages/security/rbac.py` enforce ULTRON's **12-state Champion–Challenger lifecycle**, immutable configuration integrity, provenance tracking, human approval gates, and instant rollback.

---

## 1. The 12 Lifecycle States & RBAC Transition Matrix

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> RESEARCH_ONLY: RESEARCHER / SYSTEM_LAB
    RESEARCH_ONLY --> BACKTESTED: RESEARCHER / SYSTEM_LAB
    BACKTESTED --> VALIDATED: RESEARCHER / SYSTEM_LAB
    VALIDATED --> PAPER_CANDIDATE: RESEARCHER / SYSTEM_LAB
    PAPER_CANDIDATE --> SHADOW_ACTIVE: RESEARCHER / SYSTEM_LAB
    SHADOW_ACTIVE --> PENDING_APPROVAL: RESEARCHER / SYSTEM_LAB

    DRAFT --> REJECTED
    RESEARCH_ONLY --> REJECTED
    BACKTESTED --> REJECTED
    VALIDATED --> REJECTED
    PAPER_CANDIDATE --> REJECTED
    SHADOW_ACTIVE --> REJECTED

    PENDING_APPROVAL --> APPROVED: OPERATOR or ADMIN (Human Sign-off)
    PENDING_APPROVAL --> REJECTED: OPERATOR or ADMIN

    APPROVED --> LIVE_CHAMPION: ADMIN ONLY (Preconditions Checked)
    APPROVED --> DEPRECATED: ADMIN ONLY

    LIVE_CHAMPION --> DEGRADED: Automated Drift Monitor / OPERATOR / ADMIN
    LIVE_CHAMPION --> APPROVED: ADMIN Rollback / Demote
    LIVE_CHAMPION --> DEPRECATED: ADMIN ONLY

    DEGRADED --> APPROVED: ADMIN Rollback
    DEGRADED --> DEPRECATED: ADMIN ONLY
```

| State Transition Group | Authorized Roles | Governance Purpose |
|---|---|---|
| `DRAFT` → `RESEARCH_ONLY` → `BACKTESTED` → `VALIDATED` → `PAPER_CANDIDATE` → `SHADOW_ACTIVE` → `PENDING_APPROVAL` | `RESEARCHER` / `SYSTEM_LAB` | Automated and researcher-driven lab progression; zero live authority. |
| `PENDING_APPROVAL` → `APPROVED` \| `REJECTED` | `OPERATOR` or `ADMIN` | Mandatory human review of validation metrics, DSR/PBO, cost stress, and shadow evidence. |
| `APPROVED` → `LIVE_CHAMPION` | **`ADMIN` ONLY** | Promotes a single active Champion per strategy/slot and updates `data/registry/manifest_index.json`. |
| `LIVE_CHAMPION` → `DEGRADED` | `OPERATOR` / `ADMIN` / Drift Monitor | Flags live performance deterioration for investigation without deleting audit history. |
| Rollback (`LIVE_CHAMPION`/`DEGRADED` → `APPROVED` + restoring `rollback_parent_version_id`) | **`ADMIN` ONLY** | One-click atomic rollback to prior `APPROVED` version. |

---

## 2. Immutable Provenance & SHA-256 Integrity

Every `StrategyVersionORM` row stores:
- **`config_json` & `config_sha256`:** Canonical sorted JSON serialized via `compute_config_sha256()`. Any tampering with `config_json` fails `verify_version_integrity()` (constant-time `hmac.compare_digest` check) and blocks manifest loading in Core (`ApprovedManifestLoader`).
- **`code_commit`:** Git commit or workspace build identifier.
- **`dataset_provenance`:** Exact dataset IDs, SHA-256 hashes, and chronological train/validation/holdout date ranges.
- **`validation_metrics`:** Persisted Walk-Forward, Purged CV, DSR, PBO, and Cost Stress metrics.
- **`rollback_parent_version_id`:** Explicit pointer to the previous `APPROVED` version for instant deterministic rollback.
- **`strategy_approvals`:** Immutable audit trail of every state transition (`from_state`, `to_state`, `actor`, `actor_role`, `rationale`, `decided_at_utc`).

---

## 3. Core ↔ Lab Registry Handoff (`data/registry/manifest_index.json`)

ULTRON Core (`apps/core`) never queries `ultron_lab` directly during live execution. Instead, when an `ADMIN` promotes an `APPROVED` version to `LIVE_CHAMPION` (or rolls back), `StrategyRegistry` atomically updates `data/registry/manifest_index.json` with signed/checksummed `StrategyManifest` entries. `ApprovedManifestLoader` in `packages/strategies` verifies every SHA-256 checksum before Core loads a manifest.
