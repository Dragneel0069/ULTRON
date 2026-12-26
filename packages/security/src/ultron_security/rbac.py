"""Role-Based Access Control (RBAC) policy and transition guards."""

from enum import StrEnum

from ultron_common.enums import OperatingMode, RegistryState, UserRole
from ultron_common.errors import AuthorizationError

ROLE_RANK: dict[UserRole, int] = {
    UserRole.VIEWER: 1,
    UserRole.RESEARCHER: 2,
    UserRole.OPERATOR: 3,
    UserRole.ADMIN: 4,
}


class Permission(StrEnum):
    READ_MARKET = "READ_MARKET"
    READ_REPORTS = "READ_REPORTS"
    RUN_BACKTEST = "RUN_BACKTEST"
    RUN_EXPERIMENT = "RUN_EXPERIMENT"
    PROPOSE_STRATEGY = "PROPOSE_STRATEGY"
    OPERATE_PAPER_REPLAY = "OPERATE_PAPER_REPLAY"
    SUBMIT_ORDER = "SUBMIT_ORDER"
    TOGGLE_KILL_SWITCH = "TOGGLE_KILL_SWITCH"
    APPROVE_STRATEGY = "APPROVE_STRATEGY"
    PROMOTE_LIVE_CHAMPION = "PROMOTE_LIVE_CHAMPION"
    ENABLE_LIVE_AUTOMATIC = "ENABLE_LIVE_AUTOMATIC"
    MANAGE_USERS = "MANAGE_USERS"
    MANAGE_BACKUPS = "MANAGE_BACKUPS"


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.VIEWER: frozenset({Permission.READ_MARKET, Permission.READ_REPORTS}),
    UserRole.RESEARCHER: frozenset(
        {
            Permission.READ_MARKET,
            Permission.READ_REPORTS,
            Permission.RUN_BACKTEST,
            Permission.RUN_EXPERIMENT,
            Permission.PROPOSE_STRATEGY,
        }
    ),
    UserRole.OPERATOR: frozenset(
        {
            Permission.READ_MARKET,
            Permission.READ_REPORTS,
            Permission.RUN_BACKTEST,
            Permission.RUN_EXPERIMENT,
            Permission.PROPOSE_STRATEGY,
            Permission.OPERATE_PAPER_REPLAY,
            Permission.SUBMIT_ORDER,
            Permission.TOGGLE_KILL_SWITCH,
            Permission.APPROVE_STRATEGY,
        }
    ),
    UserRole.ADMIN: frozenset(Permission),
}


def has_role(role: UserRole, minimum_role: UserRole) -> bool:
    return ROLE_RANK[role] >= ROLE_RANK[minimum_role]


def require_role(role: UserRole, minimum_role: UserRole) -> None:
    if not has_role(role, minimum_role):
        raise AuthorizationError(
            f"Role '{role.value}' lacks required privilege '{minimum_role.value}'"
        )


def has_permission(role: UserRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]


def require_permission(role: UserRole, permission: Permission) -> None:
    if not has_permission(role, permission):
        raise AuthorizationError(
            f"Role '{role.value}' lacks permission '{permission.value}'"
        )


ALLOWED_REGISTRY_TRANSITIONS: dict[RegistryState, frozenset[RegistryState]] = {
    RegistryState.DRAFT: frozenset({RegistryState.RESEARCH_ONLY, RegistryState.REJECTED}),
    RegistryState.RESEARCH_ONLY: frozenset({RegistryState.BACKTESTED, RegistryState.REJECTED}),
    RegistryState.BACKTESTED: frozenset({RegistryState.VALIDATED, RegistryState.REJECTED}),
    RegistryState.VALIDATED: frozenset({RegistryState.PAPER_CANDIDATE, RegistryState.REJECTED}),
    RegistryState.PAPER_CANDIDATE: frozenset({RegistryState.SHADOW_ACTIVE, RegistryState.REJECTED}),
    RegistryState.SHADOW_ACTIVE: frozenset({RegistryState.PENDING_APPROVAL, RegistryState.REJECTED}),
    RegistryState.PENDING_APPROVAL: frozenset({RegistryState.APPROVED, RegistryState.REJECTED}),
    RegistryState.APPROVED: frozenset({RegistryState.LIVE_CHAMPION, RegistryState.DEPRECATED}),
    RegistryState.LIVE_CHAMPION: frozenset(
        {RegistryState.DEGRADED, RegistryState.APPROVED, RegistryState.DEPRECATED}
    ),
    RegistryState.DEGRADED: frozenset({RegistryState.APPROVED, RegistryState.DEPRECATED}),
    RegistryState.DEPRECATED: frozenset(),
    RegistryState.REJECTED: frozenset(),
}


def can_transition_registry(
    role: UserRole, current: RegistryState, target: RegistryState
) -> bool:
    """Enforce SPEC 3.1 12-state Champion-Challenger transition graph & RBAC rules."""
    if target not in ALLOWED_REGISTRY_TRANSITIONS.get(current, frozenset()):
        return False

    if target == RegistryState.LIVE_CHAMPION:
        return role == UserRole.ADMIN and current == RegistryState.APPROVED
    if current == RegistryState.LIVE_CHAMPION and target in (
        RegistryState.APPROVED,
        RegistryState.DEPRECATED,
    ):
        return role == UserRole.ADMIN
    if current == RegistryState.DEGRADED and target in (
        RegistryState.APPROVED,
        RegistryState.DEPRECATED,
    ):
        return role == UserRole.ADMIN
    if current == RegistryState.APPROVED and target == RegistryState.DEPRECATED:
        return role == UserRole.ADMIN
    if target == RegistryState.APPROVED:
        return (
            current == RegistryState.PENDING_APPROVAL and has_role(role, UserRole.OPERATOR)
        )
    if current == RegistryState.PENDING_APPROVAL and target == RegistryState.REJECTED:
        return has_role(role, UserRole.OPERATOR)
    if current == RegistryState.LIVE_CHAMPION and target == RegistryState.DEGRADED:
        return has_role(role, UserRole.OPERATOR)
    return has_role(role, UserRole.RESEARCHER)


def can_enter_mode(role: UserRole, target_mode: OperatingMode) -> bool:
    """Enforce SPEC 3.7 mode transition RBAC matrix."""
    if target_mode == OperatingMode.LIVE_AUTOMATIC:
        return role == UserRole.ADMIN
    if target_mode in (
        OperatingMode.SEMI_AUTOMATIC,
        OperatingMode.PAPER,
        OperatingMode.HISTORICAL_REPLAY,
        OperatingMode.SHADOW,
        OperatingMode.SIGNAL_ONLY,
    ):
        return has_role(role, UserRole.OPERATOR)
    return has_role(role, UserRole.RESEARCHER)
