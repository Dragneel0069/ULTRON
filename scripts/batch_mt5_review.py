"""Read-only MT5 demo multi-asset H1 history collection and chronological screening."""

import argparse
import csv
import json
from pathlib import Path

from scripts.desk_review import research
from scripts.export_mt5_demo import demo_bridge
from ultron_common.schemas import Bar
from ultron_common.time_utils import now_utc
from ultron_execution.mt5_bridge.demo_history import demo_history
from ultron_universe import default_universe

SYMBOLS = (
    "XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD",
    "USDCHF", "NZDUSD", "EURJPY", "GBPJPY", "EURGBP", "AUDJPY",
)


def collect(output: Path, count: int) -> dict:
    output.mkdir(parents=True, exist_ok=False)
    report: dict = {
        "collected_at_utc": now_utc().isoformat(),
        "requested_bars": count,
        "research_only": True,
        "production_ready": False,
        "symbols": {},
    }
    histories: dict[str, list[Bar]] = {}
    with demo_bridge():
        for symbol in SYMBOLS:
            entry: dict = {}
            try:
                bars = demo_history(symbol, count)
                with (output / f"{symbol}_H1.csv").open("x", newline="", encoding="utf-8") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(Bar.model_fields))
                    writer.writeheader()
                    writer.writerows(bar.model_dump(mode="json") for bar in bars)
                entry.update(bars=len(bars), latest_close_utc=bars[-1].close_time_utc.isoformat())
                if len(bars) != count:
                    raise ValueError("Requested history count not available")
                histories[symbol] = bars
                quote = default_universe().get(symbol).quote_currency
                conversion_symbol = {"JPY": "USDJPY", "GBP": "GBPUSD"}.get(quote)
                conversion = (
                    {conversion_symbol: histories[conversion_symbol]}
                    if conversion_symbol and conversion_symbol != symbol
                    else None
                )
                entry["screen"] = research(bars, "ts_momentum", conversion)
                entry["status"] = "SCREENED"
            except Exception as exc:
                # Failure is recorded per instrument. No synthetic bars or fallback feeds.
                entry.update(status="BLOCKED", reason=type(exc).__name__)
                if isinstance(exc, ValueError):
                    entry["detail"] = str(exc)
            report["symbols"][symbol] = entry
            print(symbol, entry["status"], entry.get("bars", 0), flush=True)
    with (output / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--count", type=int, default=500)
    args = parser.parse_args()
    if not 100 <= args.count <= 5000:
        parser.error("--count must be between 100 and 5000")
    collect(args.output, args.count)


if __name__ == "__main__":
    main()

