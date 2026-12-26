"""Unit tests for ultron_common (timezones, DST, sessions, schemas, redaction, PDF)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from ultron_common.config import UltronSettings, load_yaml_config
from ultron_common.enums import (
    QUANTITATIVE_REGIMES,
    DataFeedState,
    MarketRegime,
    MarketSession,
    OperatingMode,
    SignalAction,
    SignalStatus,
    Timeframe,
)
from ultron_common.errors import ConfigurationError
from ultron_common.pdf_export import build_pdf_report
from ultron_common.redaction import REDACTED, SecretRedactingFilter, redact_mapping, redact_text
from ultron_common.schemas import Bar, RegimeState, Signal, Tick
from ultron_common.time_utils import (
    classify_market_session,
    ensure_utc,
    format_display_tz,
    is_fx_weekend_closed,
    is_gold_daily_break,
    next_fx_open_utc,
    resolve_zone,
    timeframe_seconds,
    to_display_tz,
)


def _uniform_regime_probs() -> dict[MarketRegime, float]:
    return {reg: 0.1 for reg in QUANTITATIVE_REGIMES}


def test_ensure_utc_normalizes_various_inputs() -> None:
    naive = datetime(2026, 7, 15, 10, 30, 0)
    assert ensure_utc(naive) == datetime(2026, 7, 15, 10, 30, 0, tzinfo=UTC)

    ist = timezone(timedelta(hours=5, minutes=30))
    aware_ist = datetime(2026, 7, 15, 16, 0, 0, tzinfo=ist)
    assert ensure_utc(aware_ist) == datetime(2026, 7, 15, 10, 30, 0, tzinfo=UTC)

    assert ensure_utc("2026-07-15T10:30:00Z") == datetime(2026, 7, 15, 10, 30, 0, tzinfo=UTC)
    assert ensure_utc("2026-07-15T16:00:00+05:30") == datetime(2026, 7, 15, 10, 30, 0, tzinfo=UTC)

    epoch = 1768473000.0
    assert ensure_utc(epoch) == datetime.fromtimestamp(epoch, tz=UTC)


def test_asia_kolkata_and_dst_conversions() -> None:
    winter_utc = datetime(2026, 1, 15, 13, 30, tzinfo=UTC)
    summer_utc = datetime(2026, 7, 15, 13, 30, tzinfo=UTC)

    ist_winter = to_display_tz(winter_utc, "Asia/Kolkata")
    ist_summer = to_display_tz(summer_utc, "Asia/Kolkata")
    assert ist_winter.hour == 19 and ist_winter.minute == 0
    assert ist_summer.hour == 19 and ist_summer.minute == 0
    assert "IST" in format_display_tz(summer_utc, "Asia/Kolkata")

    # DST-observing zones shift between Jan (EST/GMT) and Jul (EDT/BST)
    ny_winter = to_display_tz(winter_utc, "America/New_York")
    ny_summer = to_display_tz(summer_utc, "America/New_York")
    assert ny_winter.utcoffset() == timedelta(hours=-5)
    assert ny_summer.utcoffset() == timedelta(hours=-4)

    ldn_winter = to_display_tz(winter_utc, "Europe/London")
    ldn_summer = to_display_tz(summer_utc, "Europe/London")
    assert ldn_winter.utcoffset() == timedelta(hours=0)
    assert ldn_summer.utcoffset() == timedelta(hours=1)

    with pytest.raises(ValueError, match="Unsupported IANA timezone"):
        resolve_zone("Mars/Olympus_Mons")


@pytest.mark.parametrize(
    ("utc_dt", "expected_session"),
    [
        (datetime(2026, 1, 14, 3, 0, tzinfo=UTC), MarketSession.ASIA),
        (datetime(2026, 1, 14, 10, 0, tzinfo=UTC), MarketSession.LONDON),
        (datetime(2026, 1, 14, 14, 0, tzinfo=UTC), MarketSession.OVERLAP_LDN_NY),
        (datetime(2026, 1, 14, 19, 0, tzinfo=UTC), MarketSession.NEW_YORK),
        (datetime(2026, 1, 14, 22, 30, tzinfo=UTC), MarketSession.OFF_SESSION),
        (datetime(2026, 1, 17, 12, 0, tzinfo=UTC), MarketSession.OFF_SESSION),
    ],
)
def test_classify_market_session_windows(utc_dt: datetime, expected_session: MarketSession) -> None:
    assert classify_market_session(utc_dt) == expected_session


def test_fx_weekend_and_gold_daily_break_helpers() -> None:
    fri_open = datetime(2026, 12, 18, 21, 59, tzinfo=UTC)
    fri_closed = datetime(2026, 12, 18, 22, 0, tzinfo=UTC)
    sat_closed = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    sun_closed = datetime(2026, 12, 20, 21, 59, tzinfo=UTC)
    sun_open = datetime(2026, 12, 20, 22, 0, tzinfo=UTC)

    assert not is_fx_weekend_closed(fri_open)
    assert is_fx_weekend_closed(fri_closed)
    assert is_fx_weekend_closed(sat_closed)
    assert is_fx_weekend_closed(sun_closed)
    assert not is_fx_weekend_closed(sun_open)

    assert next_fx_open_utc(fri_closed) == sun_open
    assert next_fx_open_utc(sat_closed) == sun_open
    assert next_fx_open_utc(fri_open) == fri_open

    assert is_gold_daily_break(datetime(2026, 12, 17, 22, 30, tzinfo=UTC))
    assert not is_gold_daily_break(datetime(2026, 12, 17, 23, 0, tzinfo=UTC))
    assert timeframe_seconds(Timeframe.H4) == 14400


@pytest.mark.parametrize(
    ("action", "status"),
    [
        (SignalAction.BUY, SignalStatus.ACTIVE),
        (SignalAction.SELL, SignalStatus.ACTIVE),
        (SignalAction.HOLD, SignalStatus.ACTIVE),
        (SignalAction.BUY, SignalStatus.EXECUTED),
        (SignalAction.SELL, SignalStatus.CANCELLED),
        (SignalAction.NO_TRADE, SignalStatus.BLOCKED),
        (SignalAction.NO_TRADE, SignalStatus.INSUFFICIENT_DATA),
        (SignalAction.REJECTED, SignalStatus.REJECTED),
        (SignalAction.EXPIRED, SignalStatus.EXPIRED),
    ],
)
def test_signal_action_status_valid_pairs(action: SignalAction, status: SignalStatus) -> None:
    sig = Signal(
        signal_id="sig-1",
        strategy_id="ts_momentum",
        strategy_version="1.0.0",
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        ts_utc="2026-12-18T12:00:00Z",
        action=action,
        status=status,
    )
    assert sig.action == action
    assert sig.status == status
    assert sig.ts_utc.tzinfo == UTC


@pytest.mark.parametrize(
    ("action", "status"),
    [
        (SignalAction.BUY, SignalStatus.BLOCKED),
        (SignalAction.SELL, SignalStatus.INSUFFICIENT_DATA),
        (SignalAction.BUY, SignalStatus.REJECTED),
        (SignalAction.HOLD, SignalStatus.EXECUTED),
        (SignalAction.NO_TRADE, SignalStatus.ACTIVE),
        (SignalAction.BUY, SignalStatus.EXPIRED),
    ],
)
def test_signal_action_status_invalid_pairs_rejected(
    action: SignalAction, status: SignalStatus
) -> None:
    with pytest.raises(ValidationError):
        Signal(
            signal_id="sig-bad",
            strategy_id="ts_momentum",
            strategy_version="1.0.0",
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            ts_utc="2026-12-18T12:00:00Z",
            action=action,
            status=status,
        )


def test_regime_state_10_regime_probability_invariant() -> None:
    probs = _uniform_regime_probs()
    state = RegimeState(
        symbol="XAUUSD",
        timeframe=Timeframe.H1,
        as_of_utc="2026-12-18T12:00:00Z",
        regime_probabilities=probs,
        selected_regime=MarketRegime.STRONG_BULL_TREND,
        confidence=0.65,
    )
    assert len(state.regime_probabilities) == 10
    assert abs(sum(state.regime_probabilities.values()) - 1.0) <= 1e-6

    # Missing regime fails
    incomplete = dict(probs)
    incomplete.pop(MarketRegime.CHOPPY_WHIPSAW)
    with pytest.raises(ValidationError):
        RegimeState(
            symbol="XAUUSD",
            timeframe=Timeframe.H1,
            as_of_utc="2026-12-18T12:00:00Z",
            regime_probabilities=incomplete,
            selected_regime=MarketRegime.STRONG_BULL_TREND,
            confidence=0.5,
        )

    # Sum != 1.0 fails
    bad_sum = dict(probs)
    bad_sum[MarketRegime.STRONG_BULL_TREND] = 0.25
    with pytest.raises(ValidationError):
        RegimeState(
            symbol="XAUUSD",
            timeframe=Timeframe.H1,
            as_of_utc="2026-12-18T12:00:00Z",
            regime_probabilities=bad_sum,
            selected_regime=MarketRegime.STRONG_BULL_TREND,
            confidence=0.5,
        )

    # is_no_trade=True requires selected_regime == NO_TRADE
    with pytest.raises(ValidationError):
        RegimeState(
            symbol="XAUUSD",
            timeframe=Timeframe.H1,
            as_of_utc="2026-12-18T12:00:00Z",
            regime_probabilities=probs,
            selected_regime=MarketRegime.RANGING_MEAN_REVERSION,
            confidence=0.1,
            is_no_trade=True,
        )


def test_bar_and_tick_schema_invariants() -> None:
    with pytest.raises(ValidationError):
        Tick(
            symbol="EURUSD",
            ts_utc="2026-12-18T12:00:00Z",
            bid=1.0852,
            ask=1.0850,
            feed_state=DataFeedState.FIXTURE,
            source="test",
        )

    with pytest.raises(ValidationError):
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc="2026-12-18T12:00:00Z",
            close_time_utc="2026-12-18T13:00:00Z",
            open=1.0850,
            high=1.0840,  # invalid: high < open
            low=1.0830,
            close=1.0845,
            feed_state=DataFeedState.FIXTURE,
        )


def test_secret_redaction_text_mapping_and_log_filter() -> None:
    raw = (
        "Authorization: Bearer super_secret_jwt_token_123 "
        "openai=sk-AbCdEfGhIjKlMnOpQrSt "
        "google=AIzaSyDummyKeyValue1234567890 "
        "db=postgresql://ultron:TopSecretPass99@db.local:5432/ultron_core"
    )
    scrubbed = redact_text(raw)
    assert "super_secret_jwt_token_123" not in scrubbed
    assert "sk-AbCdEfGhIjKlMnOpQrSt" not in scrubbed
    assert "AIzaSyDummyKeyValue1234567890" not in scrubbed
    assert "TopSecretPass99" not in scrubbed
    assert REDACTED in scrubbed

    nested = redact_mapping(
        {
            "account": "paper-usd-001",
            "api_key": "secret-val",
            "nested": [{"password": "pw123", "note": "Bearer mytokenvalue99"}],
        }
    )
    assert nested["account"] == "paper-usd-001"
    assert nested["api_key"] == REDACTED
    assert nested["nested"][0]["password"] == REDACTED
    assert "mytokenvalue99" not in nested["nested"][0]["note"]

    filt = SecretRedactingFilter()
    rec = logging.LogRecord(
        name="ultron.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="token=%s",
        args=("sk-1234567890abcdef1234",),
        exc_info=None,
    )
    assert filt.filter(rec) is True
    assert "sk-1234567890abcdef1234" not in str(rec.args)


def test_pure_python_pdf_export_valid_pdf14() -> None:
    long_lines = [f"Observation line #{i}: EURUSD spread=0.8 pips (UTC)" for i in range(60)]
    pdf_bytes = build_pdf_report(
        title="ULTRON Verification Report (Asia/Kolkata)",
        metadata={"mode": "PAPER", "symbol": "XAUUSD"},
        sections=[("Summary", ["All checks passed (100%).", *long_lines])],
        tables=[("Metrics", ["Metric", "Value"], [["Sharpe", "1.45"], ["MaxDD", "-3.2%"]])],
    )
    assert pdf_bytes.startswith(b"%PDF-1.4\n")
    assert pdf_bytes.rstrip().endswith(b"%%EOF")
    assert b"/Type /Catalog" in pdf_bytes
    assert b"/Type /Pages" in pdf_bytes
    assert b"/Count 2" in pdf_bytes  # 60+ lines paginate across 2 pages
    assert b"xref" in pdf_bytes
    assert b"ULTRON Verification Report" in pdf_bytes


def test_settings_defaults_and_yaml_loader(tmp_path) -> None:
    settings = UltronSettings(_env_file=None)
    assert settings.ultron_mode == OperatingMode.PAPER
    assert settings.enable_live_automatic is False
    assert settings.display_timezone == "Asia/Kolkata"

    with pytest.raises(ConfigurationError):
        load_yaml_config(tmp_path / "missing.yaml")
