"""ULTRON broker-independent execution package.

NOTE: Live broker adapters (OandaBrokerAdapter, MT5BrokerAdapter) and live credential loaders
reside strictly under `ultron_execution.adapters` and `ultron_execution.mt5_bridge` and are
NEVER re-exported from this top-level module.
"""

from ultron_execution.brokers import (
    BrokerAccountSnapshot,
    BrokerAdapter,
    BrokerCapabilities,
    BrokerOrderResponse,
    ExecutionResult,
    StartupRecoveryReport,
    compute_position_pnl_acct,
)
from ultron_execution.engine import ExecutionEngine, ReconcileService
from ultron_execution.paper import PaperBroker
from ultron_execution.simulated import SimulatedBroker
from ultron_execution.state_machine import (
    IN_FLIGHT_RECOVERY_STATUSES,
    RECONCILIATION_EXIT_TARGETS,
    TERMINAL_ORDER_STATUSES,
    VALID_ORDER_TRANSITIONS,
    OrderStateMachine,
)

__all__ = [
    "IN_FLIGHT_RECOVERY_STATUSES",
    "RECONCILIATION_EXIT_TARGETS",
    "TERMINAL_ORDER_STATUSES",
    "VALID_ORDER_TRANSITIONS",
    "BrokerAccountSnapshot",
    "BrokerAdapter",
    "BrokerCapabilities",
    "BrokerOrderResponse",
    "ExecutionEngine",
    "ExecutionResult",
    "OrderStateMachine",
    "PaperBroker",
    "ReconcileService",
    "SimulatedBroker",
    "StartupRecoveryReport",
    "compute_position_pnl_acct",
]
