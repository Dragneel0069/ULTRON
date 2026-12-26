"""Unit tests for ultron_universe (exclusive XAUUSD + FX scope, specs, conversions)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron_common.enums import AssetClass
from ultron_common.errors import UniverseValidationError
from ultron_common.schemas import FxRateLookup
from ultron_universe import (
    DEFAULT_FOREX_MAJORS_CROSSES,
    DEFAULT_UNIVERSE_SYMBOLS,
    InstrumentSpec,
    UniverseRegistry,
    convert_amount,
    load_universe_from_yaml,
    parse_and_validate_pair,
    solve_conversion_rate,
)


def test_default_universe_contains_exact_12_fx_and_gold_instruments(
    sample_universe: UniverseRegistry,
) -> None:
    assert len(DEFAULT_FOREX_MAJORS_CROSSES) == 11
    assert len(DEFAULT_UNIVERSE_SYMBOLS) == 12
    assert set(sample_universe.list_symbols()) == set(DEFAULT_UNIVERSE_SYMBOLS)

    yaml_universe = load_universe_from_yaml(Path("configs/universe.yaml"))
    assert set(yaml_universe.list_symbols()) == set(DEFAULT_UNIVERSE_SYMBOLS)

    assert len(sample_universe.filter_by_asset_class(AssetClass.GOLD)) == 1
    assert len(sample_universe.filter_by_asset_class(AssetClass.FOREX)) == 11


@pytest.mark.parametrize(
    ("raw_symbol", "expected"),
    [
        ("XAUUSD", ("XAU", "USD", AssetClass.GOLD, "XAUUSD")),
        ("xau/usd", ("XAU", "USD", AssetClass.GOLD, "XAUUSD")),
        ("xau_eur", ("XAU", "EUR", AssetClass.GOLD, "XAUEUR")),
        ("eur/usd", ("EUR", "USD", AssetClass.FOREX, "EURUSD")),
        ("GBP_JPY", ("GBP", "JPY", AssetClass.FOREX, "GBPJPY")),
        ("eur-chf", ("EUR", "CHF", AssetClass.FOREX, "EURCHF")),
        ("USDINR", ("USD", "INR", AssetClass.FOREX, "USDINR")),
    ],
)
def test_parse_and_validate_valid_fx_and_gold_pairs(
    raw_symbol: str, expected: tuple[str, str, AssetClass, str]
) -> None:
    assert parse_and_validate_pair(raw_symbol) == expected


@pytest.mark.parametrize(
    "forbidden_symbol",
    [
        "",
        "   ",
        "BTCUSD",
        "ETHUSD",
        "BTC_USDT",
        "SOLUSD",
        "AAPL",
        "MSFT",
        "TSLA",
        "SPX",
        "US500",
        "US30",
        "NAS100",
        "NIFTY",
        "BANKNIFTY",
        "XAGUSD",
        "XPTUSD",
        "XPDUSD",
        "WTI",
        "USOIL",
        "BRENT",
        "USDXAU",
        "USDUSD",
        "AAPL261218C00200000",
        "EURUSD_FUT",
        "XYZUSD",
    ],
)
def test_parse_and_validate_hard_rejects_out_of_scope_instruments(
    forbidden_symbol: str,
) -> None:
    with pytest.raises(UniverseValidationError):
        parse_and_validate_pair(forbidden_symbol)


def test_gold_jpy_and_non_jpy_instrument_metadata(
    sample_universe: UniverseRegistry,
) -> None:
    xau = sample_universe.get("xau/usd")
    assert xau.asset_class == AssetClass.GOLD
    assert xau.pip_size == pytest.approx(0.10)
    assert xau.tick_size == pytest.approx(0.01)
    assert xau.contract_size == pytest.approx(100.0)
    assert xau.pip_value_quote(1.0) == pytest.approx(10.0)
    assert xau.broker_symbol("oanda") == "XAU_USD"
    assert xau.broker_symbol("mt5") == "XAUUSD"

    usdjpy = sample_universe.get("USDJPY")
    assert usdjpy.asset_class == AssetClass.FOREX
    assert usdjpy.pip_size == pytest.approx(0.01)
    assert usdjpy.tick_size == pytest.approx(0.001)
    assert usdjpy.tick_value_quote == pytest.approx(100.0)
    assert usdjpy.pip_value_quote(1.0) == pytest.approx(1000.0)

    eurusd = sample_universe.get("EURUSD")
    assert eurusd.pip_size == pytest.approx(0.0001)
    assert eurusd.tick_size == pytest.approx(0.00001)
    assert eurusd.tick_value_quote == pytest.approx(1.0)
    assert eurusd.contract_size == pytest.approx(100000.0)
    assert eurusd.pip_value_quote(1.0) == pytest.approx(10.0)


def test_lot_normalization_and_price_rounding(sample_universe: UniverseRegistry) -> None:
    eurusd = sample_universe.get("EURUSD")
    assert eurusd.normalize_lot(0.005) == 0.0
    assert eurusd.normalize_lot(0.129) == pytest.approx(0.12)
    assert eurusd.normalize_lot(500.0) == pytest.approx(eurusd.max_lot)
    assert eurusd.normalize_lot(-1.0) == 0.0
    assert eurusd.normalize_lot(float("nan")) == 0.0
    assert eurusd.round_price(1.085034) == pytest.approx(1.08503)

    xau = sample_universe.get("XAUUSD")
    assert xau.round_price(2640.126) == pytest.approx(2640.13)


def test_yaml_rejects_non_gold_precious_metals(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "bad_universe.yaml"
    bad_yaml.write_text(
        "allowed_precious_metals:\n  - XAU\n  - XAG\ninstruments: []\n",
        encoding="utf-8",
    )
    with pytest.raises(UniverseValidationError, match="Unsupported precious metals"):
        load_universe_from_yaml(bad_yaml)


def test_currency_conversion_direct_inverse_triangulated_and_multihop(
    sample_fx_rates: FxRateLookup,
) -> None:
    # Same currency
    rate_same, path_same = solve_conversion_rate("USD", "USD", sample_fx_rates)
    assert rate_same == pytest.approx(1.0)
    assert path_same == ["USD"]

    # Direct & inverse
    rate_dir, path_dir = solve_conversion_rate("EUR", "USD", sample_fx_rates)
    assert rate_dir == pytest.approx(1.08)
    assert path_dir == ["EUR", "USD"]

    rate_inv, path_inv = solve_conversion_rate("USD", "EUR", sample_fx_rates)
    assert rate_inv == pytest.approx(1.0 / 1.08)
    assert path_inv == ["USD", "EUR"]

    # USD pivot triangulation: EUR -> USD -> JPY
    rate_tri, path_tri = solve_conversion_rate("EUR", "JPY", sample_fx_rates)
    assert rate_tri == pytest.approx(1.08 * 150.0)
    assert path_tri == ["EUR", "USD", "JPY"]
    assert convert_amount(100.0, "EUR", "JPY", sample_fx_rates) == pytest.approx(16200.0)

    # Multi-hop BFS without USD/EUR direct bridge: CHF -> GBP -> CAD -> AUD
    chained_rates = {"GBPCHF": 1.12, "GBPCAD": 1.72, "AUDCAD": 0.88}
    rate_bfs, path_bfs = solve_conversion_rate("CHF", "AUD", chained_rates)
    expected_bfs = (1.0 / 1.12) * 1.72 * (1.0 / 0.88)
    assert rate_bfs == pytest.approx(expected_bfs)
    assert path_bfs == ["CHF", "GBP", "CAD", "AUD"]

    # Missing conversion path raises UniverseValidationError
    with pytest.raises(UniverseValidationError):
        solve_conversion_rate("EUR", "MXN", sample_fx_rates)


def test_instrument_spec_rejects_mismatched_asset_class() -> None:
    with pytest.raises(ValueError, match="AssetClass mismatch"):
        InstrumentSpec(
            canonical_symbol="EURUSD",
            base_currency="EUR",
            quote_currency="USD",
            asset_class=AssetClass.GOLD,
            pip_size=0.0001,
            tick_size=0.00001,
            tick_value_quote=1.0,
            contract_size=100000.0,
            min_lot=0.01,
            max_lot=100.0,
            lot_step=0.01,
            margin_rate=0.0333,
            default_spread_pips=1.0,
            commission_per_lot=3.5,
        )
