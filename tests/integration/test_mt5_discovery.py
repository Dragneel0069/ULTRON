"""Broker-agnostic demo discovery and symbol mapping safety checks."""

import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ultron_execution.mt5_bridge import demo_terminal
from ultron_execution.mt5_bridge.demo_symbols import discover_symbols, resolve_symbol
from ultron_universe import default_universe


def instrument(name, base, quote, *, mode=0, visible=True, custom=False, expires=0):
    return SimpleNamespace(
        name=name, currency_base=base, currency_profit=quote,
        trade_calc_mode=mode, visible=visible, custom=custom, expiration_time=expires,
    )


def test_broker_symbols_are_mapped_by_contract_metadata():
    terminal = SimpleNamespace(symbols_get=lambda: [
        instrument("EURUSD.m", "EUR", "USD"),
        instrument("pro.EURUSD", "EUR", "USD"),
        instrument("GOLD", "XAU", "USD", mode=4),
        instrument("GBPUSD.pro", "GBP", "USD"),
        instrument("EURUSD.invalid", "EUR", "JPY"),
        instrument("synthetic", "EUR", "USD", custom=True),
        instrument("dated", "XAU", "USD", expires=1),
        instrument("unrelated", "ABC", "USD"),
        instrument("hidden", "AUD", "USD", visible=False),
    ])
    mapping, excluded = discover_symbols(terminal)
    assert [item.name for item in mapping["XAUUSD"]] == ["GOLD"]
    assert [item.name for item in mapping["GBPUSD"]] == ["GBPUSD.pro"]
    assert "synthetic" in excluded and "dated" in excluded and "unrelated" in excluded
    assert "hidden" not in excluded
    spec = default_universe().get("EURUSD")
    with pytest.raises(HTTPException, match="Select a broker symbol"):
        resolve_symbol(terminal, spec)
    assert resolve_symbol(terminal, spec, "pro.EURUSD").name == "pro.EURUSD"
    with pytest.raises(HTTPException):
        resolve_symbol(terminal, spec, "synthetic")


def test_terminal_discovery_selects_unique_demo_and_never_changes_account(monkeypatch, tmp_path):
    a = demo_terminal.TerminalCandidate(tmp_path / "A" / "terminal64.exe", 1)
    b = demo_terminal.TerminalCandidate(tmp_path / "B" / "terminal64.exe", 1)
    selected = None
    live = {str(a.path): 2, str(b.path): 0}

    def init(path, *, timeout):
        nonlocal selected
        selected = path
        return True

    terminal = SimpleNamespace(
        initialize=init,
        shutdown=lambda: None,
        ACCOUNT_TRADE_MODE_DEMO=0,
        terminal_info=lambda: SimpleNamespace(connected=True, path=str((a if selected == str(a.path) else b).path.parent)),
        account_info=lambda: SimpleNamespace(trade_mode=live[selected], server="demo", login=42),
    )
    monkeypatch.setitem(sys.modules, "MetaTrader5", terminal)
    monkeypatch.setattr(demo_terminal, "running_terminals", lambda: [a, b])
    with demo_terminal.demo_terminal() as (_mt5, chosen):
        assert chosen == b
    with pytest.raises(HTTPException) as denied, demo_terminal.demo_terminal(a.terminal_id):
        pass
    assert denied.value.status_code == 403
    live[str(a.path)] = 0
    with pytest.raises(HTTPException) as ambiguous, demo_terminal.demo_terminal():
        pass
    assert ambiguous.value.status_code == 409
    with demo_terminal.demo_terminal(b.terminal_id) as (_mt5, chosen):
        assert chosen == b


def test_account_switch_during_read_is_rejected(monkeypatch, tmp_path):
    selected = demo_terminal.TerminalCandidate(tmp_path / "terminal64.exe", 1)
    account = SimpleNamespace(trade_mode=0, server="demo", login=1)
    terminal = SimpleNamespace(
        initialize=lambda *_args, **_kwargs: True,
        shutdown=lambda: None,
        ACCOUNT_TRADE_MODE_DEMO=0,
        terminal_info=lambda: SimpleNamespace(connected=True, path=str(tmp_path)),
        account_info=lambda: account,
    )
    monkeypatch.setitem(sys.modules, "MetaTrader5", terminal)
    monkeypatch.setattr(demo_terminal, "running_terminals", lambda: [selected])
    with pytest.raises(HTTPException, match="changed"), demo_terminal.demo_terminal():
        account.login = 2

def test_chart_binding_and_broker_precision(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from datetime import timedelta

    from ultron_common.enums import Timeframe
    from ultron_common.time_utils import now_utc
    from ultron_execution.mt5_bridge import demo_market

    candidate = demo_terminal.TerminalCandidate(tmp_path / "terminal64.exe", 1)
    account = SimpleNamespace(trade_mode=0, server="demo", login=1)
    info = instrument("GOLD.pro", "XAU", "USD", mode=4)
    info.digits = 3
    info.point = 0.001
    info.trade_tick_size = 0.005
    info.trade_contract_size = 75.0
    info.volume_min = 0.02
    info.volume_max = 5.0
    info.volume_step = 0.02
    timestamp = int((now_utc() - timedelta(hours=3)).timestamp())
    terminal = SimpleNamespace(
        ACCOUNT_TRADE_MODE_DEMO=0,
        TIMEFRAME_H1=60,
        account_info=lambda: account,
        symbols_get=lambda: [info],
        copy_rates_from_pos=lambda *_args: [
            dict(time=timestamp, open=2000.0, high=2005.0, low=1998.0, close=2003.0,
                 spread=15, tick_volume=40)
        ],
        symbol_info_tick=lambda _name: SimpleNamespace(bid=2003.0, ask=2003.015, time=timestamp),
    )

    @contextmanager
    def connected(_terminal_id=None):
        yield terminal, candidate

    monkeypatch.setattr(demo_market, "demo_terminal", connected)
    watch = demo_market.market_watch()
    assert watch["defaults"]["XAUUSD"] == "GOLD.pro"
    chart = demo_market.chart_history(
        "XAUUSD", Timeframe.H1, 20, candidate.terminal_id, "GOLD.pro", watch["connection_id"]
    )
    assert chart["broker_spec"]["digits"] == 3
    assert chart["broker_spec"]["contract_size"] == 75
    assert chart["quote"]["age_seconds"] > 60
    assert chart["bars"][0]["is_closed"]
    account.login = 2
    with pytest.raises(HTTPException, match="connection changed"):
        demo_market.chart_history(
            "XAUUSD", Timeframe.H1, 20, candidate.terminal_id, "GOLD.pro", watch["connection_id"]
        )
