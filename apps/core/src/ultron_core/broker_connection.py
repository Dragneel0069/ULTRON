"""Broker connection management and read-only MT5 demo discovery for CoreRuntime."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ultron_common.enums import OrderStatus, Timeframe
from ultron_common.errors import ConfigurationError
from ultron_common.redaction import redact_mapping, redact_text
from ultron_execution import BrokerAdapter, PaperBroker, SimulatedBroker
from ultron_execution.adapters.mt5 import MT5BrokerAdapter
from ultron_execution.adapters.oanda import OandaBrokerAdapter
from ultron_storage import OrderORM

if TYPE_CHECKING:
    from ultron_core.runtime import CoreRuntime


class BrokerConnectionService:
    """Manages active broker switching, connection testing, and read-only MT5 discovery."""

    def __init__(self, core: CoreRuntime) -> None:
        self._core = core
        self._active_environment: str | None = None

    def _build_adapter(self, payload: dict[str, Any]) -> tuple[BrokerAdapter, str]:
        broker_type = str(payload.get("broker_type", "")).strip().lower()
        if broker_type == "paper":
            acct_id = str(payload.get("account_id") or self._core.account_id)
            return (
                PaperBroker(
                    self._core.storage,
                    account_id=acct_id,
                    account_currency=self._core.settings.account_currency,
                    universe=self._core.universe,
                ),
                "paper",
            )
        if broker_type == "simulated":
            acct_id = str(payload.get("account_id") or self._core.account_id)
            return (
                SimulatedBroker(
                    account_id=acct_id,
                    account_currency=self._core.settings.account_currency,
                    universe=self._core.universe,
                    operating_mode=self._core.mode_machine.current_mode,
                ),
                "simulated",
            )
        if broker_type == "oanda":
            raw_env = payload.get("oanda_env") or "practice"
            oanda_env = str(raw_env).strip().lower()
            if oanda_env not in ("practice", "live"):
                raise ConfigurationError("oanda_env must be 'practice' or 'live'")
            adapter = OandaBrokerAdapter(
                api_token=payload.get("oanda_api_token"),
                account_id=payload.get("oanda_account_id"),
                environment=oanda_env,
                universe=self._core.universe,
            )
            return adapter, oanda_env
        if broker_type == "mt5":
            adapter_mt5 = MT5BrokerAdapter(
                bridge_url=payload.get("mt5_bridge_url"),
                bridge_token=payload.get("mt5_bridge_token"),
                bridge_hmac_secret=payload.get("mt5_bridge_hmac_secret"),
                mt5_login=payload.get("mt5_login"),
                mt5_server=payload.get("mt5_server"),
                universe=self._core.universe,
            )
            env_label = "bridge" if payload.get("mt5_bridge_url") else "mt5"
            return adapter_mt5, env_label
        raise ConfigurationError(f"Unsupported broker_type: {broker_type!r}")

    def _reconciliation_required(self) -> bool:
        with self._core.storage.core_session() as session:
            count = (
                session.query(OrderORM.client_order_id)
                .filter(
                    OrderORM.status.in_(
                        [
                            OrderStatus.RECONCILIATION_REQUIRED.value,
                            OrderStatus.UNKNOWN_OUTCOME.value,
                        ]
                    )
                )
                .count()
            )
        return count > 0

    @staticmethod
    def _normalize_state(status_value: str, connected: bool) -> str:
        if status_value in ("ONLINE", "OFFLINE", "BLOCKED"):
            return status_value
        return "ONLINE" if connected else "OFFLINE"

    def get_status(self) -> dict[str, Any]:
        broker = self._core.broker
        health = broker.health_check()
        caps = broker.capabilities()
        account_id: str | None = health.account_id or None
        if account_id is None:
            try:
                account_id = broker.get_account().account_id or None
            except Exception:
                account_id = None

        env = self._active_environment
        if env is None:
            if broker.adapter_id in ("paper", "simulated"):
                env = broker.adapter_id
            elif isinstance(broker, OandaBrokerAdapter):
                env = broker._environment
            elif isinstance(broker, MT5BrokerAdapter):
                env = broker._mode()

        details = redact_mapping(
            {
                "message": health.message,
                "is_live": caps.is_live,
                "requires_credentials": caps.requires_credentials,
                "reason": caps.reason,
                "operating_mode": self._core.mode_machine.current_mode.value,
            }
        )
        return {
            "active_broker": broker.adapter_id,
            "state": self._normalize_state(health.status.value, health.connected),
            "account_id": account_id,
            "environment": env,
            "details": details,
            "reconciliation_required": self._reconciliation_required(),
        }

    def connect(self, payload: dict[str, Any]) -> dict[str, Any]:
        adapter, env = self._build_adapter(payload)
        self._core.set_broker(adapter)
        self._active_environment = env
        safe_payload = redact_mapping(payload)
        self._core.audit.record(
            actor="broker_connection_service",
            role="OPERATOR",
            action="BROKER_CONNECTED",
            resource=f"broker:{adapter.adapter_id}",
            outcome="OK",
            details={"environment": env, "payload": safe_payload},
        )
        return self.get_status()

    def test_connection(self, payload: dict[str, Any]) -> dict[str, Any]:
        adapter, _ = self._build_adapter(payload)
        health = adapter.health_check()
        message = redact_text(health.message or "")
        account_snapshot: dict[str, Any] | None = None
        if health.connected:
            try:
                acct = adapter.get_account()
                account_snapshot = redact_mapping(acct.model_dump(mode="json"))
            except Exception as exc:
                err_txt = redact_text(str(exc))
                message = f"{message}; {err_txt}" if message else err_txt
        return {
            "reachable": bool(health.connected),
            "state": self._normalize_state(health.status.value, health.connected),
            "message": message,
            "account_snapshot": account_snapshot,
        }

    def disconnect(self) -> dict[str, Any]:
        paper = PaperBroker(
            self._core.storage,
            account_id=self._core.account_id,
            account_currency=self._core.settings.account_currency,
            universe=self._core.universe,
        )
        self._core.set_broker(paper)
        self._active_environment = "paper"
        self._core.audit.record(
            actor="broker_connection_service",
            role="OPERATOR",
            action="BROKER_DISCONNECTED",
            resource="broker:paper",
            outcome="OK",
            details={"reverted_to": "paper"},
        )
        return self.get_status()

    def _resolve_mt5_adapter(self) -> MT5BrokerAdapter:
        if isinstance(self._core.broker, MT5BrokerAdapter):
            return self._core.broker
        return MT5BrokerAdapter(universe=self._core.universe)

    def list_mt5_terminals(self) -> dict[str, Any]:
        mt5_adapter = self._resolve_mt5_adapter()
        mode = mt5_adapter._mode()
        if mode == "unconfigured":
            return {
                "state": "OFFLINE",
                "terminals": [],
                "message": "MT5 bridge or direct terminal is not configured",
            }
        if mode == "bridge":
            try:
                hb = mt5_adapter.send_bridge_heartbeat()
                if hb.connected:
                    return {
                        "state": "ONLINE",
                        "terminals": [
                            {
                                "id": "mt5-bridge",
                                "label": hb.account_id or "MT5 Bridge Terminal",
                                "mode": "bridge",
                                "connected": True,
                            }
                        ],
                        "message": redact_text(hb.message or "MT5 bridge connected"),
                    }
                return {
                    "state": self._normalize_state(hb.status.value, hb.connected),
                    "terminals": [],
                    "message": redact_text(hb.message or "MT5 bridge offline"),
                }
            except Exception as exc:
                return {
                    "state": "OFFLINE",
                    "terminals": [],
                    "message": redact_text(str(exc)),
                }
        try:
            from ultron_execution.mt5_bridge.demo_terminal import terminal_choices

            choices = terminal_choices()
            return {
                "state": "ONLINE" if choices else "OFFLINE",
                "terminals": choices,
                "message": "MT5 direct terminals enumerated" if choices else "No running MT5 terminals found",
            }
        except Exception as exc:
            return {
                "state": "OFFLINE",
                "terminals": [],
                "message": redact_text(str(exc)),
            }

    def get_mt5_market_watch(self) -> dict[str, Any]:
        mt5_adapter = self._resolve_mt5_adapter()
        mode = mt5_adapter._mode()
        if mode == "unconfigured":
            return {
                "state": "OFFLINE",
                "symbols": [],
                "message": "MT5 bridge or direct terminal is not configured",
            }
        if mode == "bridge":
            symbols: list[dict[str, Any]] = []
            last_error: str | None = None
            for spec in self._core.universe.all_specs():
                broker_sym = spec.broker_symbol("mt5")
                try:
                    raw = mt5_adapter._call_bridge("GET", f"/bridge/v1/symbol/{broker_sym}", None)
                    symbols.append(
                        {
                            "canonical_symbol": spec.canonical_symbol,
                            "broker_symbol": str(raw.get("symbol", broker_sym)),
                            "bid": raw.get("bid"),
                            "ask": raw.get("ask"),
                        }
                    )
                except Exception as exc:
                    last_error = redact_text(str(exc))
            if not symbols:
                return {
                    "state": "OFFLINE",
                    "symbols": [],
                    "message": last_error or "MT5 bridge Market Watch unavailable",
                }
            return {
                "state": "ONLINE",
                "symbols": symbols,
                "message": "MT5 bridge Market Watch intersected with FX/Gold universe",
            }
        try:
            from ultron_execution.mt5_bridge.demo_symbols import discover_symbols

            mt = mt5_adapter._direct_client()
            matched, _ = discover_symbols(mt)
            symbols = [
                {
                    "canonical_symbol": canonical,
                    "broker_symbol": str(opts[0].name),
                }
                for canonical, opts in sorted(matched.items())
                if opts
            ]
            return {
                "state": "ONLINE" if symbols else "OFFLINE",
                "symbols": symbols,
                "message": "MT5 direct Market Watch intersected with FX/Gold universe",
            }
        except Exception as exc:
            return {
                "state": "OFFLINE",
                "symbols": [],
                "message": redact_text(str(exc)),
            }

    @staticmethod
    def _parse_timeframe(raw: str) -> Timeframe:
        cleaned = raw.strip()
        try:
            return Timeframe(cleaned)
        except ValueError:
            pass
        upper = cleaned.upper()
        if upper in Timeframe.__members__:
            return Timeframe[upper]
        raise ConfigurationError(f"Unsupported timeframe: {raw!r}")

    def get_mt5_chart(
        self,
        symbol: str,
        timeframe: str = "H1",
        limit: int = 100,
    ) -> dict[str, Any]:
        spec = self._core.universe.get(symbol)
        tf = self._parse_timeframe(timeframe)
        if limit < 1 or limit > 5000:
            raise ConfigurationError("limit must be between 1 and 5000")

        mt5_adapter = self._resolve_mt5_adapter()
        mode = mt5_adapter._mode()
        if mode == "unconfigured":
            return {
                "symbol": spec.canonical_symbol,
                "timeframe": tf.value,
                "state": "OFFLINE",
                "bars": [],
                "message": "MT5 bridge or direct terminal is not configured",
            }
        if mode == "bridge":
            broker_sym = spec.broker_symbol("mt5")
            try:
                raw = mt5_adapter._call_bridge(
                    "GET",
                    f"/bridge/v1/bars?symbol={broker_sym}&timeframe={tf.value}&count={limit}",
                    None,
                )
                return {
                    "symbol": spec.canonical_symbol,
                    "timeframe": tf.value,
                    "state": "ONLINE",
                    "bars": list(raw.get("bars", [])),
                    "message": "ok",
                }
            except Exception as exc:
                return {
                    "symbol": spec.canonical_symbol,
                    "timeframe": tf.value,
                    "state": "OFFLINE",
                    "bars": [],
                    "message": redact_text(str(exc)),
                }
        try:
            mt = mt5_adapter._direct_client()
            tf_attr = {
                Timeframe.M1: "TIMEFRAME_M1",
                Timeframe.M5: "TIMEFRAME_M5",
                Timeframe.M15: "TIMEFRAME_M15",
                Timeframe.M30: "TIMEFRAME_M30",
                Timeframe.H1: "TIMEFRAME_H1",
                Timeframe.H4: "TIMEFRAME_H4",
                Timeframe.D1: "TIMEFRAME_D1",
                Timeframe.W1: "TIMEFRAME_W1",
                Timeframe.MN1: "TIMEFRAME_MN1",
            }.get(tf, "TIMEFRAME_H1")
            mt_tf = getattr(mt, tf_attr, None)
            rates = mt.copy_rates_from_pos(spec.broker_symbol("mt5"), mt_tf, 0, limit)
            bars = [dict(r._asdict()) if hasattr(r, "_asdict") else dict(r) for r in (rates or [])]
            return {
                "symbol": spec.canonical_symbol,
                "timeframe": tf.value,
                "state": "ONLINE" if bars else "OFFLINE",
                "bars": bars,
                "message": "ok" if bars else "No bars returned from MT5",
            }
        except Exception as exc:
            return {
                "symbol": spec.canonical_symbol,
                "timeframe": tf.value,
                "state": "OFFLINE",
                "bars": [],
                "message": redact_text(str(exc)),
            }
