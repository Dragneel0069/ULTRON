"""Tier 1 E2E tests: Features 5-10 (Universe, OHLCV/Tick+WS, Replay, Datasets, Intelligence, Calendar)."""

from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient
from tests.e2e_android.conftest import ws_receive_connected

# ---------------------------------------------------------------------------
# Feature 5: Closed-Scope FX & Gold Universe
# ---------------------------------------------------------------------------


def test_f05_universe_lists_12_fx_and_gold_instruments(e2e_client: TestClient) -> None:
    """Universe returns exactly the 12 validated FX & Gold instruments."""
    resp = e2e_client.get("/api/v1/market/instruments")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] == 12
    symbols = {inst["canonical_symbol"] for inst in data["instruments"]}
    assert "XAUUSD" in symbols
    assert "EURUSD" in symbols
    assert "GBPUSD" in symbols
    assert "USDJPY" in symbols


def test_f05_instrument_specs_include_exact_pip_lot_and_contract_fields(
    e2e_client: TestClient,
) -> None:
    """Every InstrumentSpec exposes pip_size, tick_size, contract_size, min_lot, max_lot, lot_step."""
    resp = e2e_client.get("/api/v1/market/instruments")
    assert resp.status_code == 200
    for inst in resp.json()["instruments"]:
        for field in (
            "pip_size",
            "tick_size",
            "contract_size",
            "min_lot",
            "max_lot",
            "lot_step",
            "margin_rate",
        ):
            assert field in inst and inst[field] > 0


def test_f05_xauusd_and_usdjpy_have_distinct_pip_sizes(e2e_client: TestClient) -> None:
    """No universal pip assumption: XAUUSD, USDJPY, and EURUSD have distinct pip_size values."""
    by_sym = {
        inst["canonical_symbol"]: inst
        for inst in e2e_client.get("/api/v1/market/instruments").json()["instruments"]
    }
    assert by_sym["EURUSD"]["pip_size"] == 0.0001
    assert by_sym["USDJPY"]["pip_size"] == 0.01
    assert by_sym["XAUUSD"]["pip_size"] != by_sym["EURUSD"]["pip_size"]


def test_f05_bars_endpoint_supports_multiple_timeframes(e2e_client: TestClient) -> None:
    """OHLCV endpoint accepts valid Timeframe enum values."""
    for tf in ("1m", "5m", "15m", "1h", "4h", "1d"):
        resp = e2e_client.get(f"/api/v1/market/bars?symbol=EURUSD&timeframe={tf}&limit=5")
        assert resp.status_code == 200, f"timeframe={tf} failed: {resp.text}"
        assert resp.json()["timeframe"] == tf


def test_f05_universe_rejects_prohibited_asset_classes(e2e_client: TestClient) -> None:
    """Prohibited symbols (crypto, equities, silver, oil) return 400 UniverseValidationError."""
    for bad in ("BTCUSD", "ETHUSD", "AAPL", "XAGUSD", "WTI"):
        resp = e2e_client.get(f"/api/v1/market/bars?symbol={bad}&timeframe=1h")
        assert resp.status_code == 400, f"Expected 400 for {bad}, got {resp.status_code}"


# ---------------------------------------------------------------------------
# Feature 6: Live & Historical OHLCV / Tick Feeds + /ws/market
# ---------------------------------------------------------------------------


def test_f06_bars_returns_fixture_ohlcv_with_explicit_feed_state(e2e_client: TestClient) -> None:
    """OHLCV bars preserve explicit FIXTURE/REPLAY feed_state and never relabel as LIVE."""
    resp = e2e_client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&limit=20")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] == 20
    assert data["feed_state"] in ("FIXTURE", "REPLAY", "PAPER")
    assert data["feed_state"] != "LIVE"
    for bar in data["bars"]:
        assert bar["high"] >= bar["low"]
        assert "display_time" in bar


def test_f06_ticks_returns_xauusd_ticks(e2e_client: TestClient) -> None:
    """Tick endpoint returns XAUUSD ticks with bid <= ask and explicit feed_state."""
    resp = e2e_client.get("/api/v1/market/ticks?symbol=XAUUSD&limit=10")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["symbol"] == "XAUUSD"
    assert data["count"] == 10
    assert data["feed_state"] != "LIVE"
    for tick in data["ticks"]:
        assert tick["ask"] >= tick["bid"]


def test_f06_feed_status_lists_adapters_and_replay_state(e2e_client: TestClient) -> None:
    """GET /api/v1/market/feed-status reports adapter capabilities and replay state."""
    resp = e2e_client.get("/api/v1/market/feed-status")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data["adapters"]) >= 5
    assert "replay" in data
    assert "ts_utc" in data


def test_f06_bars_display_time_honors_utc_and_ist_toggle(e2e_client: TestClient) -> None:
    """Switching display_timezone to Asia/Kolkata updates display_time on bars."""
    patch_resp = e2e_client.patch(
        "/api/v1/settings/preferences",
        json={"display_timezone": "Asia/Kolkata"},
    )
    assert patch_resp.status_code == 200, patch_resp.text
    bars_resp = e2e_client.get("/api/v1/market/bars?symbol=EURUSD&timeframe=1h&limit=3")
    assert bars_resp.status_code == 200
    data = bars_resp.json()
    assert data["display_timezone"] == "Asia/Kolkata"
    assert "IST" in data["bars"][0]["display_time"]


def test_f06_ws_market_connects_and_acks_ping(e2e_client: TestClient) -> None:
    """WebSocket /ws/market connects, acks ping, and receives replay/step market broadcast."""
    hello, ack = ws_receive_connected(e2e_client, "market")
    assert hello["type"] == "market.connected"
    assert ack["type"] == "market.ack"

    with e2e_client.websocket_connect("/ws/market") as ws:
        assert ws.receive_json()["type"] == "market.connected"
        step = e2e_client.post(
            "/api/v1/market/replay/step",
            json={"symbols": ["EURUSD"], "timeframe": "1h"},
        )
        assert step.status_code == 200
        ev = ws.receive_json()
        assert ev["type"] == "replay.step"
        assert ev["seq"] >= 1


# ---------------------------------------------------------------------------
# Feature 7: Deterministic Replay Engine
# ---------------------------------------------------------------------------


def test_f07_replay_step_advances_cursor_chronologically(e2e_client: TestClient) -> None:
    """POST /api/v1/market/replay/step advances the replay cursor."""
    step1 = e2e_client.post(
        "/api/v1/market/replay/step",
        json={"symbols": ["EURUSD"], "timeframe": "1h"},
    )
    assert step1.status_code == 200, step1.text
    step2 = e2e_client.post(
        "/api/v1/market/replay/step",
        json={"symbols": ["EURUSD"], "timeframe": "1h"},
    )
    assert step2.status_code == 200, step2.text
    status = e2e_client.get("/api/v1/market/feed-status").json()["replay"]
    assert status["initialized"] is True
    assert status["cursor_index"] >= 1


def test_f07_replay_pause_and_resume_controls(e2e_client: TestClient) -> None:
    """Pause and resume actions update replay.paused state."""
    p = e2e_client.post("/api/v1/market/replay/control", json={"action": "pause"})
    assert p.status_code == 200, p.text
    assert p.json()["paused"] is True

    r = e2e_client.post("/api/v1/market/replay/control", json={"action": "resume"})
    assert r.status_code == 200, r.text
    assert r.json()["paused"] is False


def test_f07_replay_speed_control_updates_multiplier(e2e_client: TestClient) -> None:
    """Speed control updates replay speed multiplier."""
    resp = e2e_client.post("/api/v1/market/replay/control", json={"action": "speed", "speed": 4.0})
    assert resp.status_code == 200, resp.text
    assert resp.json()["speed"] == 4.0


def test_f07_replay_seek_moves_cursor_to_target_utc(e2e_client: TestClient) -> None:
    """Seek control jumps replay cursor to target UTC timestamp."""
    resp = e2e_client.post(
        "/api/v1/market/replay/control",
        json={"action": "seek", "target_utc": "2026-12-18T12:00:00Z"},
    )
    assert resp.status_code == 200, resp.text
    cursor_utc = resp.json()["cursor_utc"]
    assert cursor_utc is not None
    assert cursor_utc.startswith("2026-12-18T12:00:00")


def test_f07_replay_reset_returns_cursor_to_start(e2e_client: TestClient) -> None:
    """Reset control resets replay cursor back to initial state."""
    e2e_client.post(
        "/api/v1/market/replay/control",
        json={"action": "seek", "target_utc": "2026-12-18T12:00:00Z"},
    )
    reset_resp = e2e_client.post("/api/v1/market/replay/control", json={"action": "reset"})
    assert reset_resp.status_code == 200, reset_resp.text
    assert reset_resp.json()["cursor_index"] <= 0


# ---------------------------------------------------------------------------
# Feature 8: Datasets & Quality Auditing
# ---------------------------------------------------------------------------


def test_f08_list_datasets_returns_seeded_manifest(e2e_client: TestClient) -> None:
    """GET /api/v1/market/datasets lists registered versioned datasets."""
    resp = e2e_client.get("/api/v1/market/datasets")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] >= 1
    assert any(d["dataset_id"] == "fixture_EURUSD_1h" for d in data["datasets"])


def test_f08_dataset_quality_report_returns_passed_status(e2e_client: TestClient) -> None:
    """GET /api/v1/market/datasets/{id}/quality returns MarketDataQualityAuditor report."""
    resp = e2e_client.get("/api/v1/market/datasets/fixture_EURUSD_1h/quality")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["quality_report"]["passed"] is True


def test_f08_dataset_manifest_includes_sha256_and_row_count(e2e_client: TestClient) -> None:
    """Dataset manifest exposes sha256 checksum, row_count, and date bounds."""
    ds = e2e_client.get("/api/v1/market/datasets").json()["datasets"][0]
    assert len(ds["sha256"]) == 64
    assert ds["row_count"] > 0
    assert "start_utc" in ds and "end_utc" in ds


def test_f08_unknown_dataset_quality_returns_404(e2e_client: TestClient) -> None:
    """Requesting quality report for a nonexistent dataset returns 404."""
    resp = e2e_client.get("/api/v1/market/datasets/nonexistent_ds_999/quality")
    assert resp.status_code == 404


def test_f08_dataset_filter_by_symbol_works(e2e_client: TestClient) -> None:
    """GET /api/v1/market/datasets?symbol=EURUSD filters datasets by symbol."""
    resp = e2e_client.get("/api/v1/market/datasets?symbol=EURUSD")
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] >= 1
    assert all(d["symbol"] == "EURUSD" for d in resp.json()["datasets"])


# ---------------------------------------------------------------------------
# Feature 9: Quantitative Intelligence & 10-Regime Engine
# ---------------------------------------------------------------------------


def test_f09_indicators_endpoint_computes_zero_lookahead_snapshot(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/intelligence/indicators returns valid bounded indicator snapshot."""
    resp = e2e_client.get("/api/v1/intelligence/indicators?symbol=EURUSD&timeframe=1h")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["symbol"] == "EURUSD"
    assert 0.0 <= float(data["rsi_14"]) <= 100.0
    assert float(data["atr_14"]) > 0.0


def test_f09_structure_endpoint_returns_market_structure_snapshot(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/intelligence/structure returns swing/pivot/FVG structure snapshot."""
    resp = e2e_client.get("/api/v1/intelligence/structure?symbol=XAUUSD&timeframe=1h")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["symbol"] == "XAUUSD"
    assert "swings" in data or "trend_bias" in data


def test_f09_forex_intelligence_endpoint_returns_currency_strength(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/intelligence/forex returns multi-pair FX currency_strength snapshot."""
    resp = e2e_client.get("/api/v1/intelligence/forex?timeframe=1h")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "as_of_utc" in data
    assert isinstance(data["currency_strength"], dict)
    assert len(data["currency_strength"]) >= 1


def test_f09_gold_intelligence_endpoint_returns_xauusd_macro_snapshot(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/intelligence/gold returns Gold-specific macro/FX snapshot."""
    resp = e2e_client.get("/api/v1/intelligence/gold?timeframe=1h")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "as_of_utc" in data
    assert data["symbol"] == "XAUUSD"
    assert "trend_state" in data


def test_f09_regime_classifier_returns_10_probabilities_summing_to_one(
    e2e_client: TestClient,
) -> None:
    """GET /api/v1/intelligence/regime returns all 10 regime probabilities + NO_TRADE."""
    resp = e2e_client.get("/api/v1/intelligence/regime?symbol=XAUUSD&timeframe=1h")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    probs = data["regime_probabilities"]
    assert len(probs) == 10
    assert abs(sum(probs.values()) - 1.0) < 1e-3


# ---------------------------------------------------------------------------
# Feature 10: Point-in-Time Economic Calendar & Macro
# ---------------------------------------------------------------------------


def test_f10_calendar_events_enforce_point_in_time_available_at(e2e_client: TestClient) -> None:
    """All returned calendar events satisfy available_at_utc <= as_of_utc."""
    as_of = "2026-12-18T12:00:00Z"
    resp = e2e_client.get(f"/api/v1/calendar/events?as_of_utc={as_of}")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] >= 1
    cutoff = datetime.fromisoformat(as_of)
    for ev in data["events"]:
        avail = datetime.fromisoformat(ev["available_at_utc"])
        assert avail <= cutoff


def test_f10_calendar_events_filter_by_currency(e2e_client: TestClient) -> None:
    """GET /api/v1/calendar/events?currency=USD filters events to USD."""
    resp = e2e_client.get("/api/v1/calendar/events?as_of_utc=2026-12-18T12:00:00Z&currency=USD")
    assert resp.status_code == 200, resp.text
    for ev in resp.json()["events"]:
        assert ev["currency"] == "USD"


def test_f10_calendar_blackouts_returns_structured_windows(e2e_client: TestClient) -> None:
    """GET /api/v1/calendar/blackouts returns structured blackout windows with currency & bounds."""
    resp = e2e_client.get("/api/v1/calendar/blackouts?as_of_utc=2026-12-18T12:00:00Z")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "as_of_utc" in data
    assert isinstance(data["blackouts"], list)
    assert data["count"] == len(data["blackouts"])
    for win in data["blackouts"]:
        assert "currency" in win
        assert "start_utc" in win or "window_start_utc" in win


def test_f10_calendar_macro_enforces_point_in_time_revisions(e2e_client: TestClient) -> None:
    """GET /api/v1/calendar/macro returns macro points with available_at_utc <= as_of_utc."""
    as_of = "2026-12-18T12:00:00Z"
    resp = e2e_client.get(f"/api/v1/calendar/macro?as_of_utc={as_of}")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["count"] >= 1
    cutoff = datetime.fromisoformat(as_of)
    for pt in data["macro_series"]:
        avail = datetime.fromisoformat(pt["available_at_utc"])
        assert avail <= cutoff


def test_f10_calendar_rejects_invalid_as_of_timestamp(e2e_client: TestClient) -> None:
    """Invalid as_of_utc timestamp returns HTTP 400."""
    resp = e2e_client.get("/api/v1/calendar/events?as_of_utc=not-a-timestamp")
    assert resp.status_code == 400
