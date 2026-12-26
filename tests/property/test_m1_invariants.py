"""Hypothesis property-based tests for M1 foundational invariants."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from ultron_common.enums import (
    QUANTITATIVE_REGIMES,
    SignalAction,
    SignalStatus,
    Timeframe,
)
from ultron_common.redaction import redact_mapping, redact_text
from ultron_common.schemas import RegimeState, Signal
from ultron_common.time_utils import ensure_utc, to_display_tz
from ultron_security.rate_limit import SlidingWindowRateLimiter
from ultron_universe import InstrumentSpec, convert_amount, default_universe, solve_conversion_rate

_UNIVERSE = default_universe()
_VALID_FX_CURRENCIES = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD")


@given(
    amount=st.floats(min_value=1e-3, max_value=1e7, allow_nan=False, allow_infinity=False),
    eur_usd=st.floats(min_value=0.5, max_value=2.5, allow_nan=False, allow_infinity=False),
    usd_jpy=st.floats(min_value=60.0, max_value=250.0, allow_nan=False, allow_infinity=False),
    gbp_usd=st.floats(min_value=0.6, max_value=2.5, allow_nan=False, allow_infinity=False),
    aud_usd=st.floats(min_value=0.3, max_value=1.5, allow_nan=False, allow_infinity=False),
    src_idx=st.integers(min_value=0, max_value=4),
    dst_idx=st.integers(min_value=0, max_value=4),
)
@settings(max_examples=100)
def test_property_currency_conversion_roundtrip_and_triangulation(
    amount: float,
    eur_usd: float,
    usd_jpy: float,
    gbp_usd: float,
    aud_usd: float,
    src_idx: int,
    dst_idx: int,
) -> None:
    """In a consistent USD-star rate tree, A -> B -> A round-trips accurately."""
    ccys = ("USD", "EUR", "JPY", "GBP", "AUD")
    src, dst = ccys[src_idx], ccys[dst_idx]
    rates = {
        "EURUSD": eur_usd,
        "USDJPY": usd_jpy,
        "GBPUSD": gbp_usd,
        "AUDUSD": aud_usd,
    }
    converted = convert_amount(amount, src, dst, rates)
    roundtrip = convert_amount(converted, dst, src, rates)
    assert roundtrip == pytest.approx(amount, rel=1e-9, abs=1e-9)

    rate_ab, _ = solve_conversion_rate(src, dst, rates)
    rate_ba, _ = solve_conversion_rate(dst, src, rates)
    assert rate_ab * rate_ba == pytest.approx(1.0, rel=1e-9)


@given(
    raw_lots=st.floats(min_value=-10.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    symbol=st.sampled_from(["XAUUSD", "EURUSD", "USDJPY", "GBPJPY"]),
)
@settings(max_examples=100)
def test_property_normalize_lot_never_rounds_up_and_respects_bounds(
    raw_lots: float, symbol: str
) -> None:
    spec: InstrumentSpec = _UNIVERSE.get(symbol)
    normalized = spec.normalize_lot(raw_lots)
    if raw_lots < spec.min_lot:
        assert normalized == 0.0
    else:
        assert spec.min_lot <= normalized <= spec.max_lot
        assert normalized <= raw_lots + 1e-12
        steps = normalized / spec.lot_step
        assert abs(steps - round(steps)) < 1e-8


@given(
    dt=st.datetimes(
        min_value=datetime(2020, 1, 1),
        max_value=datetime(2030, 12, 31),
    ),
    offset_minutes=st.integers(min_value=-720, max_value=840),
    tz_name=st.sampled_from(["Asia/Kolkata", "America/New_York", "Europe/London", "UTC"]),
)
@settings(max_examples=80)
def test_property_utc_display_timezone_roundtrip_preserves_instant(
    dt: datetime, offset_minutes: int, tz_name: str
) -> None:
    aware = dt.replace(tzinfo=timezone(timedelta(minutes=offset_minutes)))
    utc_dt = ensure_utc(aware)
    assert utc_dt.tzinfo == UTC
    displayed = to_display_tz(utc_dt, tz_name)
    restored = ensure_utc(displayed)
    assert restored == utc_dt


@given(
    action=st.sampled_from(list(SignalAction)),
    status=st.sampled_from(list(SignalStatus)),
)
def test_property_signal_action_status_pairing(
    action: SignalAction, status: SignalStatus
) -> None:
    valid = (
        (status in (SignalStatus.BLOCKED, SignalStatus.INSUFFICIENT_DATA) and action == SignalAction.NO_TRADE)
        or (status == SignalStatus.REJECTED and action == SignalAction.REJECTED)
        or (status == SignalStatus.EXPIRED and action == SignalAction.EXPIRED)
        or (
            status == SignalStatus.ACTIVE
            and action in (SignalAction.BUY, SignalAction.SELL, SignalAction.HOLD)
        )
        or (
            status in (SignalStatus.EXECUTED, SignalStatus.CANCELLED)
            and action in (SignalAction.BUY, SignalAction.SELL)
        )
    )
    kwargs = {
        "signal_id": "prop-sig",
        "strategy_id": "ts_momentum",
        "strategy_version": "1.0.0",
        "symbol": "XAUUSD",
        "timeframe": Timeframe.H1,
        "ts_utc": datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        "action": action,
        "status": status,
    }
    if valid:
        sig = Signal(**kwargs)
        assert sig.action == action and sig.status == status
    else:
        with pytest.raises(ValidationError):
            Signal(**kwargs)


@given(
    weights=st.lists(
        st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
        min_size=10,
        max_size=10,
    ).filter(lambda xs: sum(xs) > 1e-6)
)
@settings(max_examples=80)
def test_property_regime_probabilities_simplex_invariant(weights: list[float]) -> None:
    total = sum(weights)
    probs = {reg: w / total for reg, w in zip(QUANTITATIVE_REGIMES, weights, strict=True)}
    best_reg = max(probs, key=lambda r: probs[r])
    state = RegimeState(
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        regime_probabilities=probs,
        selected_regime=best_reg,
        confidence=min(1.0, max(0.0, probs[best_reg])),
    )
    assert math.isclose(sum(state.regime_probabilities.values()), 1.0, abs_tol=1e-6)


@given(
    secret_suffix=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-",
        min_size=14,
        max_size=32,
    )
)
@settings(max_examples=60)
def test_property_secret_redaction_never_leaks_api_keys(secret_suffix: str) -> None:
    openai_like = f"sk-{secret_suffix}"
    scrubbed_txt = redact_text(f"failure calling llm with key={openai_like}")
    assert openai_like not in scrubbed_txt

    scrubbed_map = redact_mapping({"nested": {"api_key": openai_like, "note": openai_like}})
    assert openai_like not in str(scrubbed_map)


@given(
    max_req=st.integers(min_value=1, max_value=15),
    window=st.floats(min_value=1.0, max_value=60.0, allow_nan=False, allow_infinity=False),
    attempts=st.integers(min_value=1, max_value=30),
)
@settings(max_examples=60)
def test_property_rate_limiter_never_exceeds_window_budget(
    max_req: int, window: float, attempts: int
) -> None:
    now = 100.0
    limiter = SlidingWindowRateLimiter(
        max_requests=max_req, window_seconds=window, clock=lambda: now
    )
    admitted = sum(1 for _ in range(attempts) if limiter.allow("client"))
    assert admitted == min(max_req, attempts)
