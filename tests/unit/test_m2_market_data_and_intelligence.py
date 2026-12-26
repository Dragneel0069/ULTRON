"""Unit tests for M2: ultron_market_data and ultron_intelligence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ultron_common.enums import (
    QUANTITATIVE_REGIMES,
    AdapterStatus,
    DataFeedState,
    MarketRegime,
    OperatingMode,
    Timeframe,
)
from ultron_common.errors import FeedDegradedError, LookaheadViolationError
from ultron_common.schemas import Bar, CalendarBlackoutWindow, MacroSeriesPoint, MarketSnapshot
from ultron_intelligence import (
    MarketStructureConfig,
    RegimeClassifier,
    RegimeClassifierConfig,
    adx,
    analyze_market_structure,
    atr,
    bollinger_bands,
    compute_forex_intelligence,
    compute_gold_intelligence,
    compute_indicator_snapshot,
    donchian_channel,
    ema,
    kaufman_efficiency_ratio,
    keltner_channel,
    log_returns,
    macd,
    realized_volatility,
    rolling_zscore,
    rsi,
    select_point_in_time_macro,
    sma,
)
from ultron_market_data import (
    AdapterRegistry,
    CentralBankRateAdapter,
    CSVMarketDataAdapter,
    DeterministicReplayEngine,
    DukascopyAdapter,
    EconomicCalendarAdapter,
    FredMacroAdapter,
    LocalCalendarAndMacroAdapter,
    MarketDataQualityAuditor,
    MT5DataAdapter,
    OandaDataAdapter,
    ParquetMarketDataAdapter,
    ReconnectManager,
    resolve_feed_state,
    validate_feed_for_mode,
)


def _make_bars(
    symbol: str = "EURUSD",
    count: int = 80,
    start_price: float = 1.0800,
    step_delta: float = 0.0005,
    timeframe: Timeframe = Timeframe.H1,
    start_dt: datetime | None = None,
    spread_pips: float = 1.0,
) -> list[Bar]:
    t0 = start_dt or datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    bars: list[Bar] = []
    px = start_price
    for i in range(count):
        open_dt = t0 + timedelta(hours=i)
        close_dt = open_dt + timedelta(hours=1)
        nxt = round(px + step_delta, 5)
        hi = round(max(px, nxt) + 0.0004, 5)
        lo = round(min(px, nxt) - 0.0003, 5)
        bars.append(
            Bar(
                symbol=symbol,
                timeframe=timeframe,
                open_time_utc=open_dt,
                close_time_utc=close_dt,
                open=px,
                high=hi,
                low=lo,
                close=nxt,
                volume=1000.0 + i,
                spread_pips=spread_pips,
                feed_state=DataFeedState.FIXTURE,
                is_closed=True,
            )
        )
        px = nxt
    return bars


def test_csv_parquet_and_replay_adapters_and_no_silent_live_substitution() -> None:
    csv_adapter = CSVMarketDataAdapter(fixtures_dir=Path("data/fixtures"), replay_dir=Path("data/replay"))
    pq_adapter = ParquetMarketDataAdapter(fixtures_dir=Path("data/fixtures"), replay_dir=Path("data/replay"))

    assert csv_adapter.capabilities().status == AdapterStatus.ONLINE
    assert pq_adapter.capabilities().status == AdapterStatus.ONLINE

    csv_bars = csv_adapter.fetch_bars("EURUSD", Timeframe.H1, limit=25)
    pq_bars = pq_adapter.fetch_bars("EURUSD", Timeframe.H1, limit=25)
    assert len(csv_bars) == 25
    assert len(pq_bars) == 25
    assert csv_bars[0].open_time_utc == pq_bars[0].open_time_utc
    assert csv_bars[0].feed_state == DataFeedState.FIXTURE

    # Must NEVER silently substitute FIXTURE/REPLAY when LIVE is requested
    with pytest.raises(FeedDegradedError):
        csv_adapter.fetch_bars("EURUSD", Timeframe.H1, requested_feed_state=DataFeedState.LIVE)
    with pytest.raises(FeedDegradedError):
        pq_adapter.fetch_bars("XAUUSD", Timeframe.H1, requested_feed_state=DataFeedState.LIVE)

    # Replay step-by-step zero-lookahead cursor
    replay = DeterministicReplayEngine.from_directory(
        "data/replay", symbols=["EURUSD"], timeframes=[Timeframe.H1]
    )
    assert replay.total_steps > 10
    with pytest.raises(LookaheadViolationError):
        replay.visible_bars("EURUSD", Timeframe.H1)

    frame0 = replay.step()
    assert frame0 is not None
    assert len(replay.visible_bars("EURUSD", Timeframe.H1)) == 1

    future_ts = frame0.cursor_utc + timedelta(hours=5)
    with pytest.raises(LookaheadViolationError):
        replay.visible_bars("EURUSD", Timeframe.H1, as_of_utc=future_ts)


def test_external_adapters_fail_closed_offline_or_blocked() -> None:
    adapters = [
        MT5DataAdapter(),
        OandaDataAdapter(),
        DukascopyAdapter(),
        FredMacroAdapter(),
        CentralBankRateAdapter(),
        EconomicCalendarAdapter(),
    ]
    reg = AdapterRegistry()
    for ad in adapters:
        caps = ad.capabilities()
        assert caps.status in (AdapterStatus.BLOCKED, AdapterStatus.OFFLINE)
        if hasattr(ad, "fetch_bars"):
            reg.register_market_adapter(ad)  # type: ignore[arg-type]
            with pytest.raises(FeedDegradedError):
                ad.fetch_bars("EURUSD", Timeframe.H1)  # type: ignore[attr-defined]
        else:
            reg.register_macro_adapter(ad)  # type: ignore[arg-type]
            with pytest.raises(FeedDegradedError):
                ad.fetch_macro_series(as_of_utc=datetime(2026, 12, 18, tzinfo=UTC))  # type: ignore[attr-defined]

    assert len(reg.list_capabilities()) == 6


def test_quality_auditor_detects_missing_duplicate_non_monotonic_outlier_and_stale() -> None:
    auditor = MarketDataQualityAuditor(zscore_threshold=5.0, atr_spike_multiplier=6.0)
    clean = _make_bars(count=40)
    ok_rep = auditor.audit_bars(
        clean,
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=clean[-1].close_time_utc + timedelta(seconds=30),
        max_stale_seconds=120.0,
    )
    assert ok_rep.passed is True
    assert ok_rep.missing_bars == 0

    # Inject gap, duplicate, non-monotonic order, and extreme outlier
    corrupted = list(clean)
    del corrupted[15]  # missing 1 bar
    corrupted.insert(20, clean[19])  # duplicate
    corrupted[25], corrupted[26] = corrupted[26], corrupted[25]  # non-monotonic
    corrupted[-1] = corrupted[-1].model_copy(
        update={"high": 1.9500, "close": 1.9000}
    )  # >25% outlier

    bad_rep = auditor.audit_bars(
        corrupted,
        symbol="EURUSD",
        timeframe=Timeframe.H1,
        as_of_utc=corrupted[-1].close_time_utc + timedelta(seconds=600),
        max_stale_seconds=120.0,
    )
    assert bad_rep.passed is False
    assert bad_rep.missing_bars >= 1
    assert bad_rep.duplicate_bars >= 1
    assert bad_rep.non_monotonic_count >= 1
    assert bad_rep.outlier_count >= 1
    assert bad_rep.stale_seconds == pytest.approx(600.0)


def test_point_in_time_calendar_and_macro_revisions() -> None:
    adapter = LocalCalendarAndMacroAdapter(
        "data/fixtures/economic_calendar.csv", "data/fixtures/macro_series.csv"
    )
    assert adapter.capabilities().status == AdapterStatus.ONLINE

    # Before US_NFP_2026_11 revision 1 (available_at 2026-12-04 13:30Z)
    before_rev = adapter.fetch_calendar_events(
        as_of_utc=datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
        currency="USD",
    )
    nfp_before = next(e for e in before_rev if e.event_id == "US_NFP_2026_11")
    assert nfp_before.revision_seq == 0
    assert nfp_before.actual == pytest.approx(185.0)

    # After revision 1 becomes available
    after_rev = adapter.fetch_calendar_events(
        as_of_utc=datetime(2026, 12, 5, 12, 0, tzinfo=UTC),
        currency="USD",
    )
    nfp_after = next(e for e in after_rev if e.event_id == "US_NFP_2026_11")
    assert nfp_after.revision_seq == 1
    assert nfp_after.actual == pytest.approx(178.0)

    # Direct select_point_in_time_macro check
    pts = [
        MacroSeriesPoint(
            series_id="US10Y_REAL_YIELD",
            currency="USD",
            period_label="2026-11",
            release_time_utc=datetime(2026, 12, 1, 21, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 1, 21, 0, tzinfo=UTC),
            revision_seq=0,
            value=1.74,
        ),
        MacroSeriesPoint(
            series_id="US10Y_REAL_YIELD",
            currency="USD",
            period_label="2026-11",
            release_time_utc=datetime(2026, 12, 1, 21, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 15, 21, 0, tzinfo=UTC),
            revision_seq=1,
            value=1.71,
        ),
    ]
    pit_early = select_point_in_time_macro(pts, datetime(2026, 12, 10, tzinfo=UTC))
    pit_late = select_point_in_time_macro(pts, datetime(2026, 12, 16, tzinfo=UTC))
    assert pit_early[0].value == pytest.approx(1.74)
    assert pit_late[0].value == pytest.approx(1.71)


def test_reconnect_and_feed_mode_guards() -> None:
    rm = ReconnectManager("oanda", base_delay_seconds=2.0, max_delay_seconds=16.0, max_attempts=3)
    t0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    s1 = rm.record_failure("timeout", at_utc=t0)
    assert s1.consecutive_failures == 1
    assert rm.next_delay_seconds(1) == pytest.approx(2.0)
    assert rm.next_delay_seconds(2) == pytest.approx(4.0)
    assert not rm.can_attempt(at_utc=t0 + timedelta(seconds=1))
    assert rm.can_attempt(at_utc=t0 + timedelta(seconds=2))
    rm.record_failure("timeout2", at_utc=t0 + timedelta(seconds=2))
    rm.record_failure("timeout3", at_utc=t0 + timedelta(seconds=6))
    assert rm.is_exhausted() is True

    assert (
        resolve_feed_state(
            source_feed_state=DataFeedState.FIXTURE,
            adapter_status=AdapterStatus.ONLINE,
        )
        == DataFeedState.FIXTURE
    )
    assert (
        resolve_feed_state(
            source_feed_state=DataFeedState.LIVE,
            adapter_status=AdapterStatus.ONLINE,
            age_seconds=30.0,
        )
        == DataFeedState.DELAYED
    )
    with pytest.raises(FeedDegradedError):
        validate_feed_for_mode(OperatingMode.LIVE_AUTOMATIC, DataFeedState.REPLAY)


def test_causal_ta_indicators_and_zero_lookahead_prefix_invariance() -> None:
    bars = _make_bars(count=60, step_delta=0.0004)
    prefix = bars[:40]

    assert sma(bars, 20, up_to_idx=39) == sma(prefix, 20)
    assert ema(bars, 20, up_to_idx=39) == ema(prefix, 20)
    assert rsi(bars, 14, up_to_idx=39) == rsi(prefix, 14)
    assert atr(bars, 14, up_to_idx=39) == atr(prefix, 14)
    assert macd(bars, up_to_idx=39) == macd(prefix)
    assert adx(bars, 14, up_to_idx=39) == adx(prefix, 14)
    assert bollinger_bands(bars, 20, up_to_idx=39) == bollinger_bands(prefix, 20)
    assert keltner_channel(bars, up_to_idx=39) == keltner_channel(prefix)
    assert donchian_channel(bars, 20, up_to_idx=39) == donchian_channel(prefix, 20)
    assert rolling_zscore(bars, 20, up_to_idx=39) == rolling_zscore(prefix, 20)
    assert kaufman_efficiency_ratio(bars, 10, up_to_idx=39) == kaufman_efficiency_ratio(prefix, 10)
    assert realized_volatility(bars, 20, up_to_idx=39) == realized_volatility(prefix, 20)
    assert log_returns(bars, up_to_idx=39) == log_returns(prefix)

    snap = compute_indicator_snapshot(bars, up_to_idx=39)
    assert snap.bar_index == 39
    assert snap.ema_20 is not None and snap.rsi_14 is not None

    # Unclosed bar triggers LookaheadViolationError
    unclosed = list(prefix)
    unclosed[-1] = unclosed[-1].model_copy(update={"is_closed": False})
    with pytest.raises(LookaheadViolationError):
        ema(unclosed, 10)


def test_market_structure_causal_confirmation_bar_invariant() -> None:
    # Construct oscillating price series with clear swings
    t0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    closes = [
        1.080, 1.082, 1.085, 1.089, 1.086, 1.083, 1.081, 1.084, 1.088, 1.093,
        1.090, 1.086, 1.084, 1.087, 1.092, 1.097, 1.093, 1.089, 1.087, 1.091,
        1.096, 1.101, 1.098, 1.094, 1.090, 1.085, 1.080, 1.076,
    ]
    bars = [
        Bar(
            symbol="EURUSD",
            timeframe=Timeframe.H1,
            open_time_utc=t0 + timedelta(hours=i),
            close_time_utc=t0 + timedelta(hours=i + 1),
            open=c - 0.0005,
            high=c + 0.0008,
            low=c - 0.0008,
            close=c,
            volume=1000.0,
            spread_pips=1.0,
            feed_state=DataFeedState.FIXTURE,
            is_closed=True,
        )
        for i, c in enumerate(closes)
    ]
    cfg = MarketStructureConfig(swing_radius=2)
    snap = analyze_market_structure(bars, cfg)
    assert snap.swings, "Expected confirmed swing points"
    for sp in snap.swings:
        assert sp.confirmed_at_bar == sp.index + cfg.swing_radius
    for fvg in snap.fair_value_gaps:
        assert fvg.confirmed_at_bar == fvg.created_bar + 2


def test_fx_gold_intel_and_10_regime_classifier_hysteresis_and_no_trade() -> None:
    eur_bars = _make_bars("EURUSD", count=60, start_price=1.0800, step_delta=0.0006)
    xau_bars = _make_bars("XAUUSD", count=60, start_price=2620.0, step_delta=1.50)
    macro = [
        MacroSeriesPoint(
            series_id="FED_FUNDS",
            currency="USD",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            value=4.25,
        ),
        MacroSeriesPoint(
            series_id="ECB_DFR",
            currency="EUR",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            value=2.75,
        ),
        MacroSeriesPoint(
            series_id="US10Y_REAL_YIELD",
            currency="USD",
            period_label="2026-12",
            release_time_utc=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            available_at_utc=datetime(2026, 12, 1, 0, 0, tzinfo=UTC),
            value=1.70,
            previous=1.85,
        ),
    ]
    fx_intel = compute_forex_intelligence({"EURUSD": eur_bars}, macro_points=macro)
    assert fx_intel.carry_differentials["EURUSD"] == pytest.approx(-1.5)
    gold_intel = compute_gold_intelligence(
        xau_bars, {"EURUSD": eur_bars}, macro_points=macro
    )
    assert gold_intel.real_yield_regime == "FALLING_TAILWIND"
    assert gold_intel.trend_state in ("BULLISH", "STRONG_BULL")

    # 10-regime classifier & hysteresis
    clf = RegimeClassifier(RegimeClassifierConfig(min_dwell_bars=3, confirm_bars=2, switch_margin=0.10))
    reg_state = clf.classify(eur_bars)
    assert set(reg_state.regime_probabilities.keys()) == set(QUANTITATIVE_REGIMES)
    assert sum(reg_state.regime_probabilities.values()) == pytest.approx(1.0, abs=1e-6)
    assert reg_state.is_no_trade is False

    # MACRO_EVENT_SHOCK triggers immediately bypassing dwell
    shock_state = clf.classify(eur_bars, macro_shock_detected=True)
    assert shock_state.selected_regime == MarketRegime.MACRO_EVENT_SHOCK

    # Calendar blackout forces operational NO_TRADE
    blackout = CalendarBlackoutWindow(
        event_id="FOMC",
        currency="USD",
        title="FOMC Rate Decision",
        impact="HIGH",
        start_utc=eur_bars[-1].close_time_utc - timedelta(minutes=10),
        end_utc=eur_bars[-1].close_time_utc + timedelta(minutes=10),
    )
    no_trade_state = clf.classify(eur_bars, blackout_windows=[blackout])
    assert no_trade_state.is_no_trade is True
    assert no_trade_state.selected_regime == MarketRegime.NO_TRADE

    # Offline feed forces NO_TRADE
    snap_offline = MarketSnapshot(
        symbol="EURUSD",
        ts_utc=eur_bars[-1].close_time_utc,
        bid=1.10,
        ask=1.1001,
        mid=1.10005,
        spread_pips=1.0,
        feed_state=DataFeedState.OFFLINE,
    )
    off_state = clf.classify(eur_bars, snapshot=snap_offline)
    assert off_state.is_no_trade is True
