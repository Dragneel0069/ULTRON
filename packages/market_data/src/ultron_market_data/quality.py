"""Market data quality auditor and dataset manifest versioning."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ultron_common.enums import Timeframe
from ultron_common.schemas import Bar, DataQualityReport, DatasetManifest
from ultron_common.time_utils import (
    ensure_utc,
    is_fx_weekend_closed,
    is_gold_daily_break,
    timeframe_seconds,
)
from ultron_market_data.protocol import build_dataset_manifest
from ultron_universe import parse_and_validate_pair


class MarketDataQualityAuditor:
    """Audits OHLCV bars for completeness, monotonicity, integrity, outliers, and staleness."""

    def __init__(
        self,
        *,
        zscore_threshold: float = 6.0,
        atr_spike_multiplier: float = 8.0,
        outlier_window: int = 50,
    ) -> None:
        if zscore_threshold <= 0 or atr_spike_multiplier <= 0 or outlier_window < 5:
            raise ValueError("Invalid MarketDataQualityAuditor parameters")
        self.zscore_threshold = zscore_threshold
        self.atr_spike_multiplier = atr_spike_multiplier
        self.outlier_window = outlier_window

    @staticmethod
    def _extract_bar_fields(item: Bar | Mapping[str, Any]) -> tuple[
        datetime | None,
        datetime | None,
        float,
        float,
        float,
        float,
        float,
        bool,
    ]:
        if isinstance(item, Bar):
            return (
                item.open_time_utc,
                item.close_time_utc,
                float(item.open),
                float(item.high),
                float(item.low),
                float(item.close),
                float(item.volume),
                True,
            )
        try:
            open_dt = ensure_utc(item["open_time_utc"])
            close_dt = ensure_utc(item["close_time_utc"])
            o = float(item["open"])
            h = float(item["high"])
            lo = float(item["low"])
            c = float(item["close"])
            v = float(item.get("volume", 0.0))
            ohlc_valid = (
                all(math.isfinite(x) and x > 0 for x in (o, h, lo, c))
                and math.isfinite(v)
                and v >= 0
                and close_dt >= open_dt
                and h >= max(o, c, lo)
                and lo <= min(o, c, h)
            )
            return open_dt, close_dt, o, h, lo, c, v, ohlc_valid
        except Exception:
            return None, None, math.nan, math.nan, math.nan, math.nan, 0.0, False

    @staticmethod
    def _is_closed_market_timestamp(
        dt: datetime,
        *,
        is_gold: bool,
        timeframe: Timeframe,
    ) -> bool:
        step_sec = timeframe_seconds(timeframe)
        if step_sec >= 86400:
            return dt.weekday() >= 5
        if is_gold:
            return is_gold_daily_break(dt)
        return is_fx_weekend_closed(dt)

    def _count_missing_between(
        self,
        prev_open: datetime,
        curr_open: datetime,
        *,
        timeframe: Timeframe,
        is_gold: bool,
    ) -> int:
        step_sec = timeframe_seconds(timeframe)
        if step_sec <= 0 or curr_open <= prev_open:
            return 0
        delta_sec = (curr_open - prev_open).total_seconds()
        if delta_sec <= step_sec:
            return 0

        # For weekly/monthly bars, approximate via nominal period
        if timeframe in (Timeframe.W1, Timeframe.MN1):
            gaps = int(round(delta_sec / step_sec)) - 1
            return max(0, gaps)

        step = timedelta(seconds=step_sec)
        # Fast-forward whole weeks if gap > 7 days to keep O(1) for long gaps
        missing = 0
        cursor = prev_open + step
        if (curr_open - cursor).days >= 14:
            whole_weeks = (curr_open - cursor).days // 7 - 1
            if whole_weeks > 0:
                bars_per_week = (
                    5 if timeframe == Timeframe.D1 else ((115 if is_gold else 120) * 3600) // step_sec
                )
                missing += max(0, whole_weeks * bars_per_week)
                cursor += timedelta(days=whole_weeks * 7)

        while cursor < curr_open:
            if not self._is_closed_market_timestamp(cursor, is_gold=is_gold, timeframe=timeframe):
                missing += 1
            cursor += step
        return missing

    def audit_bars(
        self,
        bars: Sequence[Bar | Mapping[str, Any]],
        *,
        symbol: str,
        timeframe: Timeframe,
        dataset_id: str | None = None,
        as_of_utc: datetime | None = None,
        max_stale_seconds: float | None = 300.0,
        respect_market_hours: bool = False,
    ) -> DataQualityReport:
        """Audit a bar sequence and emit a DataQualityReport."""
        _, _, _, canonical = parse_and_validate_pair(symbol)
        is_gold = canonical.startswith("XAU")
        notes: list[str] = []

        if not bars:
            notes.append("No bars supplied for quality audit")
            return DataQualityReport(
                dataset_id=dataset_id,
                symbol=canonical,
                timeframe=timeframe,
                missing_bars=0,
                duplicate_bars=0,
                non_monotonic_count=0,
                invalid_ohlc_count=0,
                outlier_count=0,
                stale_seconds=0.0,
                passed=False,
                notes=notes,
            )

        seen_opens: set[datetime] = set()
        prev_open: datetime | None = None
        last_close: datetime | None = None
        prev_close_price: float | None = None

        missing_bars = 0
        duplicate_bars = 0
        non_monotonic_count = 0
        invalid_ohlc_count = 0
        outlier_count = 0

        hist_returns: list[float] = []
        hist_trs: list[float] = []

        for item in bars:
            open_dt, close_dt, o, h, lo, c, _vol, ohlc_valid = self._extract_bar_fields(item)
            if not ohlc_valid or open_dt is None or close_dt is None:
                invalid_ohlc_count += 1
                continue

            if open_dt in seen_opens:
                duplicate_bars += 1
            else:
                seen_opens.add(open_dt)

            if prev_open is not None:
                if open_dt < prev_open:
                    non_monotonic_count += 1
                elif open_dt > prev_open:
                    missing_bars += self._count_missing_between(
                        prev_open, open_dt, timeframe=timeframe, is_gold=is_gold
                    )

            prev_open = open_dt if prev_open is None else max(prev_open, open_dt)
            last_close = close_dt if last_close is None else max(last_close, close_dt)

            # Causal outlier detection (log-return z-score and ATR range multiple)
            bar_range = h - lo
            tr = (
                bar_range
                if prev_close_price is None
                else max(bar_range, abs(h - prev_close_price), abs(lo - prev_close_price))
            )
            ret = (
                math.log(c / prev_close_price)
                if prev_close_price is not None and prev_close_price > 0 and c > 0
                else None
            )

            z_val = 0.0
            if ret is not None and len(hist_returns) >= 10:
                win_r = hist_returns[-self.outlier_window :]
                mean_r = sum(win_r) / len(win_r)
                var_r = sum((x - mean_r) ** 2 for x in win_r) / max(1, len(win_r) - 1)
                std_r = math.sqrt(var_r)
                if std_r > 1e-12:
                    z_val = abs(ret - mean_r) / std_r

            tr_ratio = 0.0
            if len(hist_trs) >= 10:
                win_tr = hist_trs[-self.outlier_window :]
                mean_tr = sum(win_tr) / len(win_tr)
                if mean_tr > 1e-12:
                    tr_ratio = tr / mean_tr

            is_outlier = (
                (z_val > self.zscore_threshold and tr_ratio > self.atr_spike_multiplier)
                or tr_ratio > (self.atr_spike_multiplier * 2.0)
                or (ret is not None and abs(ret) > 0.25)
            )

            if is_outlier:
                outlier_count += 1
            else:
                if ret is not None:
                    hist_returns.append(ret)
                hist_trs.append(tr)

            prev_close_price = c

        stale_seconds = 0.0
        stale_failed = False
        if as_of_utc is not None and last_close is not None:
            as_of = ensure_utc(as_of_utc)
            stale_seconds = max(0.0, (as_of - last_close).total_seconds())
            market_closed_now = respect_market_hours and self._is_closed_market_timestamp(
                as_of, is_gold=is_gold, timeframe=timeframe
            )
            if (
                max_stale_seconds is not None
                and not market_closed_now
                and stale_seconds > max_stale_seconds
            ):
                stale_failed = True
                notes.append(
                    f"Feed stale by {stale_seconds:.1f}s (limit {max_stale_seconds:.1f}s)"
                )

        if missing_bars > 0:
            notes.append(f"Detected {missing_bars} missing bar(s)")
        if duplicate_bars > 0:
            notes.append(f"Detected {duplicate_bars} duplicate bar timestamp(s)")
        if non_monotonic_count > 0:
            notes.append(f"Detected {non_monotonic_count} non-monotonic bar timestamp(s)")
        if invalid_ohlc_count > 0:
            notes.append(f"Detected {invalid_ohlc_count} invalid OHLC bar(s)")
        if outlier_count > 0:
            notes.append(f"Detected {outlier_count} extreme price/ATR outlier bar(s)")

        passed = (
            missing_bars == 0
            and duplicate_bars == 0
            and non_monotonic_count == 0
            and invalid_ohlc_count == 0
            and outlier_count == 0
            and not stale_failed
        )

        return DataQualityReport(
            dataset_id=dataset_id,
            symbol=canonical,
            timeframe=timeframe,
            missing_bars=missing_bars,
            duplicate_bars=duplicate_bars,
            non_monotonic_count=non_monotonic_count,
            invalid_ohlc_count=invalid_ohlc_count,
            outlier_count=outlier_count,
            stale_seconds=round(stale_seconds, 3),
            passed=passed,
            notes=notes,
        )

    @staticmethod
    def build_manifest(
        *,
        dataset_id: str,
        symbol: str,
        timeframe: Timeframe,
        source_path: str | Path,
        bars: Sequence[Bar],
        source_adapter: str,
        version: str = "1.0.0",
    ) -> DatasetManifest:
        """Create a SHA-256 versioned DatasetManifest for an audited bar dataset."""
        return build_dataset_manifest(
            dataset_id=dataset_id,
            symbol=symbol,
            timeframe=timeframe,
            source_path=source_path,
            bars=bars,
            source_adapter=source_adapter,
            version=version,
        )
