"""Read-only research and operational review. No broker order or registry writes."""

import argparse
import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from ultron_backtest.simulator import EventDrivenSimulator
from ultron_common.enums import DataFeedState, Timeframe
from ultron_common.schemas import Bar
from ultron_common.time_utils import classify_market_session, now_utc
from ultron_execution.mt5_bridge.demo_history import demo_history
from ultron_lab.runner import PluginEvaluatorAdapter
from ultron_lab_engine.models import TradeAttribution
from ultron_lab_engine.self_improvement import SelfImprovementEngine
from ultron_market_data.quality import MarketDataQualityAuditor
from ultron_strategies.candidates import build_candidate_strategy_registry
from ultron_strategies.registry_loader import ApprovedManifestLoader
from ultron_universe import default_universe


def _gap_windows(bars: list[Bar]) -> list[tuple[Bar, Bar]]:
    return [
        (prev, curr)
        for prev, curr in zip(bars, bars[1:], strict=False)
        if curr.open_time_utc > prev.close_time_utc
    ]


def _is_weekend_open_gap(prev: Bar, curr: Bar) -> bool:
    """Scheduled Sat 00:00 -> Mon 00:00 closure (48h) seen on some MT5 demo feeds."""
    start, end = prev.close_time_utc, curr.open_time_utc
    hours = (end - start).total_seconds() / 3600
    return (
        end.weekday() == 0
        and end.hour == 0
        and 47 <= hours <= 51
        and (
            (start.weekday() == 4 and start.hour == 23)
            or (start.weekday() == 5 and start.hour == 0)
        )
    )


def research(
    bars: list[Bar], strategy: str, conversion_bars: dict[str, list[Bar]] | None = None
) -> dict:
    if len(bars) < 100:
        raise ValueError("Need at least 100 closed H1 bars for the chronological screen")
    symbol = default_universe().get(bars[0].symbol).canonical_symbol
    for bar in bars:
        if (
            bar.symbol != symbol
            or bar.timeframe != Timeframe.H1
            or not bar.is_closed
            or bar.close_time_utc - bar.open_time_utc != timedelta(hours=1)
            or bar.feed_state != bars[0].feed_state
            or bar.spread_pips <= 0
            or bar.feed_state not in (DataFeedState.REPLAY, DataFeedState.FIXTURE)
            or bar.close_time_utc > now_utc()
        ):
            raise ValueError("Invalid historical input or mixed provenance")
    audit = MarketDataQualityAuditor().audit_bars(
        bars,
        symbol=symbol,
        timeframe=Timeframe.H1,
        respect_market_hours=True,
        max_stale_seconds=None,
    )
    gaps = _gap_windows(bars)
    scheduled_gap_window = bool(gaps) and all(
        _is_weekend_open_gap(prev, curr) for prev, curr in gaps
    )
    only_missing_bars = (
        audit.duplicate_bars == 0
        and audit.non_monotonic_count == 0
        and audit.invalid_ohlc_count == 0
        and audit.outlier_count == 0
    )
    if not audit.passed and not (only_missing_bars and scheduled_gap_window):
        raise ValueError(audit.notes)

    digest = hashlib.sha256(
        json.dumps(
            [b.model_dump(mode="json") for b in bars], sort_keys=True, allow_nan=False
        ).encode()
    ).hexdigest()
    conversion_digests = {}
    for conversion_symbol, quotes in (conversion_bars or {}).items():
        if not quotes or any(
            bar.symbol != conversion_symbol
            or bar.feed_state != bars[0].feed_state
            or bar.timeframe != Timeframe.H1
            or not bar.is_closed
            or bar.close_time_utc > now_utc()
            or bar.close_time_utc - bar.open_time_utc != timedelta(hours=1)
            for bar in quotes
        ):
            raise ValueError("Invalid conversion history provenance")
        conversion_digests[conversion_symbol] = hashlib.sha256(
            json.dumps(
                [b.model_dump(mode="json") for b in quotes], sort_keys=True, allow_nan=False
            ).encode()
        ).hexdigest()
    plugin = build_candidate_strategy_registry()[strategy]
    split = len(bars) * 7 // 10
    segments = {}
    for label, series in (("earlier", bars[:split]), ("later", bars[split:])):
        result = EventDrivenSimulator().run_single(
            PluginEvaluatorAdapter(plugin),
            series,
            symbol,
            Timeframe.H1,
            require_stop_loss=True,
            conversion_bars=conversion_bars,
        )
        diagnosis = SelfImprovementEngine.layer2_diagnose_performance(
            strategy, SelfImprovementEngine.layer1_trade_memory_attribution(result.trades)
        )
        segments[label] = dict(
            start=series[0].open_time_utc.isoformat(),
            end=series[-1].close_time_utc.isoformat(),
            bars=len(series),
            metrics=result.metrics.model_dump(mode="json"),
            diagnosis=diagnosis.model_dump(mode="json"),
            assumptions=result.assumptions.model_dump(mode="json"),
        )
    return dict(
        dataset_sha256=digest,
        conversion_dataset_sha256=conversion_digests,
        source=bars[0].feed_state.value,
        symbol=symbol,
        strategy=strategy,
        version=plugin.version,
        segments=segments,
        quality=audit.model_dump(mode="json"),
        data_complete=audit.passed,
        gap_windows=[
            {
                "from": prev.close_time_utc.isoformat(),
                "to": curr.open_time_utc.isoformat(),
            }
            for prev, curr in gaps
        ],
        research_only=True,
    )


def _write_snapshot(directory: Path, payload: dict) -> str:
    """Atomically publish a content-addressed, repeatable paper outcome snapshot."""
    data = json.dumps(payload, sort_keys=True, allow_nan=False, indent=2).encode()
    digest = hashlib.sha256(data).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{digest}.json"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if destination.read_bytes() != data:
                raise ValueError("Paper outcome snapshot digest mismatch") from None
    finally:
        temporary.unlink()
    return digest


def review(db: Path, account: str, strategy: str, outcome_dir: Path | None = None) -> dict:
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        state = conn.execute(
            "SELECT operating_mode, reconciliation_required FROM broker_accounts WHERE account_id=?",
            (account,),
        ).fetchone()
        if not state or state[0] != "PAPER":
            raise ValueError("Expected a paper account")
        switch = conn.execute("SELECT active FROM kill_switch_state WHERE id=1").fetchone()
        pending = conn.execute(
            """SELECT COUNT(*) FROM orders WHERE account_id=? AND status IN
            ('UNKNOWN_OUTCOME','RECONCILIATION_REQUIRED','SUBMITTED','PERSISTED_INTENT','CANCEL_PENDING')""",
            (account,),
        ).fetchone()[0]
        # realized_pnl_acct includes swap and excludes entry commission; commission is the cost drag.
        rows = conn.execute(
            """SELECT symbol, realized_pnl_acct - commission_acct, commission_acct,
            position_id, opened_at_utc, closed_at_utc
            FROM positions WHERE account_id=? AND strategy_id=? AND status='CLOSED'
            AND closed_at_utc IS NOT NULL AND julianday(closed_at_utc)<=julianday('now')
            ORDER BY closed_at_utc, position_id""",
            (account, strategy),
        ).fetchall()

    # Only aggregate outcomes enter the Lab diagnosis. Never transfer account identifiers.
    pnl = [row[1] for row in rows]
    by_symbol: dict[str, float] = {}
    by_session: dict[str, float] = {}
    outcomes = []
    for symbol, value, cost, position_id, opened, closed in rows:
        session_name = classify_market_session(opened).value
        by_symbol[symbol] = by_symbol.get(symbol, 0.0) + value
        by_session[session_name] = by_session.get(session_name, 0.0) + value
        outcomes.append(
            dict(
                outcome_id=hashlib.sha256(position_id.encode()).hexdigest(),
                symbol=symbol,
                net_pnl_acct=value,
                commission_acct=cost,
                opened_at_utc=opened,
                closed_at_utc=closed,
                market_session=session_name,
            )
        )
    loss = -sum(min(v, 0) for v in pnl)
    attribution = TradeAttribution(
        sample_size=len(rows),
        net_pnl_acct=sum(pnl),
        by_symbol=by_symbol,
        total_cost_drag_acct=sum(row[2] for row in rows),
        expectancy_acct=sum(pnl) / max(len(rows), 1),
        win_rate_pct=100 * sum(v > 0 for v in pnl) / max(len(rows), 1),
        profit_factor=sum(max(v, 0) for v in pnl) / loss if loss else None,
    )
    diagnosis = SelfImprovementEngine.layer2_diagnose_performance(strategy, attribution)
    index = ApprovedManifestLoader().load()
    blockers = [
        "Paper observation only",
        "Independent forward validation and production approval required",
    ]
    if not switch or switch[0]:
        blockers.append("Kill switch active or unknown")
    if pending or state[1]:
        blockers.append("Order reconciliation required")
    if not index.has_live_champion or index.integrity_errors:
        blockers.append("Missing or invalid champion")
    if diagnosis.status != "HEALTHY":
        blockers.append(diagnosis.status)
    snapshot_digest = None
    if outcome_dir is not None:
        snapshot_digest = _write_snapshot(
            outcome_dir,
            dict(source="PAPER", strategy=strategy, forward_evidence=False, outcomes=outcomes),
        )
    return dict(
        production_ready=False,
        paper_outcome_snapshot_sha256=snapshot_digest,
        by_session=by_session,
        blockers=blockers,
        unresolved_orders=pending,
        diagnosis=diagnosis.model_dump(mode="json"),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strategy", choices=build_candidate_strategy_registry(), default="ts_momentum"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv", type=Path)
    source.add_argument("--mt5-demo-symbol")
    source.add_argument("--paper-db", type=Path)
    parser.add_argument("--save-bars", type=Path, help="Write validated MT5 demo bars to a new CSV")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--outcome-dir", type=Path)
    parser.add_argument("--account", default="paper-usd-001")
    args = parser.parse_args(argv)
    if args.save_bars and not args.mt5_demo_symbol:
        parser.error("--save-bars requires --mt5-demo-symbol")
    if args.outcome_dir and not args.paper_db:
        parser.error("--outcome-dir requires --paper-db")
    if args.paper_db:
        report = review(args.paper_db, args.account, args.strategy, args.outcome_dir)
    else:
        if args.csv:
            with args.csv.open(newline="") as stream:
                bars = [Bar.model_validate(row) for row in csv.DictReader(stream)]
        else:
            bars = demo_history(args.mt5_demo_symbol, args.count)
        if args.save_bars:
            with args.save_bars.open("x", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(Bar.model_fields))
                writer.writeheader()
                writer.writerows(bar.model_dump(mode="json") for bar in bars)
        report = research(bars, args.strategy)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

