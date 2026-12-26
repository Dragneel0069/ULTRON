"""Durable OrderStatus state machine with guarded RECONCILIATION_REQUIRED exits."""

from ultron_common.enums import OrderStatus, UserRole
from ultron_common.errors import StateTransitionError

RECONCILIATION_EXIT_TARGETS: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.FILLED,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.BROKER_REJECTED,
    }
)

TERMINAL_ORDER_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.RISK_REJECTED,
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.BROKER_REJECTED,
    }
)

IN_FLIGHT_RECOVERY_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.PERSISTED_INTENT,
        OrderStatus.SUBMITTED,
        OrderStatus.ACKNOWLEDGED,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.UNKNOWN_OUTCOME,
    }
)

VALID_ORDER_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.CREATED: frozenset(
        {OrderStatus.VALIDATED, OrderStatus.RISK_REJECTED, OrderStatus.CANCELLED}
    ),
    OrderStatus.VALIDATED: frozenset(
        {OrderStatus.RISK_APPROVED, OrderStatus.RISK_REJECTED, OrderStatus.CANCELLED}
    ),
    OrderStatus.RISK_APPROVED: frozenset(
        {OrderStatus.PERSISTED_INTENT, OrderStatus.CANCELLED}
    ),
    OrderStatus.RISK_REJECTED: frozenset(),
    OrderStatus.PERSISTED_INTENT: frozenset(
        {
            OrderStatus.SUBMITTED,
            OrderStatus.CANCELLED,
            OrderStatus.UNKNOWN_OUTCOME,
            OrderStatus.RECONCILIATION_REQUIRED,
        }
    ),
    OrderStatus.SUBMITTED: frozenset(
        {
            OrderStatus.ACKNOWLEDGED,
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCEL_PENDING,
            OrderStatus.CANCELLED,
            OrderStatus.EXPIRED,
            OrderStatus.BROKER_REJECTED,
            OrderStatus.UNKNOWN_OUTCOME,
            OrderStatus.RECONCILIATION_REQUIRED,
        }
    ),
    OrderStatus.ACKNOWLEDGED: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCEL_PENDING,
            OrderStatus.CANCELLED,
            OrderStatus.EXPIRED,
            OrderStatus.BROKER_REJECTED,
            OrderStatus.UNKNOWN_OUTCOME,
            OrderStatus.RECONCILIATION_REQUIRED,
        }
    ),
    OrderStatus.PARTIALLY_FILLED: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCEL_PENDING,
            OrderStatus.CANCELLED,
            OrderStatus.EXPIRED,
            OrderStatus.UNKNOWN_OUTCOME,
            OrderStatus.RECONCILIATION_REQUIRED,
        }
    ),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCEL_PENDING: frozenset(
        {
            OrderStatus.CANCELLED,
            OrderStatus.FILLED,
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.UNKNOWN_OUTCOME,
            OrderStatus.RECONCILIATION_REQUIRED,
        }
    ),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.EXPIRED: frozenset(),
    OrderStatus.BROKER_REJECTED: frozenset(),
    OrderStatus.UNKNOWN_OUTCOME: frozenset({OrderStatus.RECONCILIATION_REQUIRED}),
    OrderStatus.RECONCILIATION_REQUIRED: RECONCILIATION_EXIT_TARGETS,
}


class OrderStateMachine:
    """Enforces valid OrderStatus transitions and reconciliation exit guards."""

    @staticmethod
    def can_transition(from_status: OrderStatus, to_status: OrderStatus) -> bool:
        return to_status in VALID_ORDER_TRANSITIONS.get(from_status, frozenset())

    @staticmethod
    def validate_transition(
        from_status: OrderStatus,
        to_status: OrderStatus,
        *,
        via_reconcile: bool = False,
        actor_role: UserRole | str | None = None,
        has_matched_broker_record: bool = False,
    ) -> OrderStatus:
        """Validate transition, enforcing ReconcileService/RBAC guard for RECONCILIATION_REQUIRED exits."""
        if not OrderStateMachine.can_transition(from_status, to_status):
            raise StateTransitionError(
                f"Invalid order transition: {from_status.value} -> {to_status.value}"
            )

        if from_status == OrderStatus.RECONCILIATION_REQUIRED:
            if not via_reconcile:
                raise StateTransitionError(
                    "Exit from RECONCILIATION_REQUIRED is permitted ONLY via ReconcileService"
                )
            role_val = actor_role.value if isinstance(actor_role, UserRole) else str(actor_role or "")
            is_privileged = role_val in (UserRole.OPERATOR.value, UserRole.ADMIN.value)
            if not (has_matched_broker_record or is_privileged):
                raise StateTransitionError(
                    "Exit from RECONCILIATION_REQUIRED requires matched broker record or OPERATOR/ADMIN audit resolution"
                )

        return to_status
