"""Typed domain exceptions for ULTRON."""

from typing import Any


class UltronError(Exception):
    """Base domain error carrying a structured code and safe metadata."""

    code: str = "ULTRON_ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class UniverseValidationError(UltronError):
    """Raised when an instrument falls outside the closed-scope Gold/Forex universe."""

    code = "UNIVERSE_VALIDATION_ERROR"


class LookaheadViolationError(UltronError):
    """Raised on any future-bar, unconfirmed-pivot, or future-revision access."""

    code = "LOOKAHEAD_VIOLATION_ERROR"


class HoldoutContaminationError(UltronError):
    """Raised when a locked final holdout dataset is queried repeatedly during tuning."""

    code = "HOLDOUT_CONTAMINATION_ERROR"


class RiskVetoError(UltronError):
    """Raised when the deterministic RiskEngine vetoes an order or modification."""

    code = "RISK_VETO_ERROR"


class ReconciliationRequiredError(UltronError):
    """Raised when execution state is ambiguous and trading must freeze until reconciled."""

    code = "RECONCILIATION_REQUIRED"


class FeedDegradedError(UltronError):
    """Raised when market data is stale, missing, offline, or mismatched for requested mode."""

    code = "FEED_DEGRADED_ERROR"


class AuthorizationError(UltronError):
    """Raised on unauthenticated access or insufficient RBAC role permissions."""

    code = "AUTHORIZATION_ERROR"


class StateTransitionError(UltronError):
    """Raised when an invalid mode, order, or registry state transition is attempted."""

    code = "STATE_TRANSITION_ERROR"


class ConfigurationError(UltronError):
    """Raised when required configuration is malformed or invalid."""

    code = "CONFIGURATION_ERROR"
