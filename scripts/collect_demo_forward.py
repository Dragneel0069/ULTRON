"""Collect actual newly closed demo bars for a prospective observation window.

This collector records market observations only. It never submits orders or
sets strategy registry forward evidence.
"""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from scripts.batch_mt5_review import SYMBOLS
from scripts.export_mt5_demo import demo_bridge
from ultron_common.time_utils import ensure_utc, now_utc
from ultron_execution.mt5_bridge.demo_history import demo_history


def observe(database: Path) -> dict:
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS trial (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                began_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS observations (
                symbol TEXT NOT NULL,
                closed_at_utc TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                PRIMARY KEY (symbol, closed_at_utc)
            );
            """
        )
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO trial VALUES (1, ?)", (now_utc().isoformat(),)
            )
        start = ensure_utc(conn.execute("SELECT began_at_utc FROM trial WHERE id=1").fetchone()[0])
        result: dict = {
            "began_at_utc": start.isoformat(),
            "production_ready": False,
            "forward_execution_evidence": False,
            "symbols": {},
        }
        with demo_bridge():
            for symbol in SYMBOLS:
                try:
                    bars = demo_history(symbol, 24)
                    observed = now_utc()
                    inserted = 0
                    with conn:
                        for bar in bars:
                            # Only accept observations opened after the trial started.
                            # Older history cannot become prospective evidence.
                            if bar.open_time_utc < start:
                                continue
                            if bar.close_time_utc > observed:
                                raise ValueError("Future bar rejected")
                            payload = bar.model_dump_json()
                            digest = hashlib.sha256(payload.encode()).hexdigest()
                            existing = conn.execute(
                                "SELECT payload_sha256 FROM observations "
                                "WHERE symbol=? AND closed_at_utc=?",
                                (symbol, bar.close_time_utc.isoformat()),
                            ).fetchone()
                            if existing:
                                if existing[0] != digest:
                                    raise ValueError("Previously observed market bar changed")
                                continue
                            conn.execute(
                                "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
                                (symbol, bar.close_time_utc.isoformat(), observed.isoformat(),
                                 payload, digest),
                            )
                            inserted += 1
                    result["symbols"][symbol] = {
                        "status": "OBSERVED" if inserted else "WAITING_FOR_NEW_CLOSED_BARS",
                        "new_observations": inserted,
                    }
                except Exception as exc:
                    result["symbols"][symbol] = {
                        "status": "BLOCKED",
                        "reason": type(exc).__name__,
                    }
        result["total_observations"] = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    print(json.dumps(observe(args.database), indent=2))


if __name__ == "__main__":
    main()
