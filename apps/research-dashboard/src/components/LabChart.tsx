import React, { useEffect, useRef } from 'react';
import { ColorType, createChart, type IChartApi, type Time, type UTCTimestamp } from 'lightweight-charts';
import type { Bar, EquityPoint } from '../types/lab';
import type { DisplayTimezone } from '../utils/timezone';
import { formatChartTime } from '../utils/timezone';

export const LabCandlestickChart: React.FC<{
  symbol: string;
  bars: Bar[];
  timezone: DisplayTimezone;
  height?: number;
}> = ({ symbol, bars, timezone, height = 340 }) => {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || bars.length === 0) return;

    let chart: IChartApi | null = null;
    let observer: ResizeObserver | null = null;

    try {
      chart = createChart(el, {
        width: el.clientWidth || 760,
        height,
        layout: {
          background: { type: ColorType.Solid, color: '#0B0F17' },
          textColor: '#94A3B8',
          fontFamily: 'JetBrains Mono, ui-monospace, monospace',
          fontSize: 11,
        },
        grid: {
          vertLines: { color: '#1F2937' },
          horzLines: { color: '#1F2937' },
        },
        timeScale: {
          borderColor: '#1F2937',
          timeVisible: true,
          tickMarkFormatter: (time: Time) =>
            typeof time === 'number' ? formatChartTime(time, timezone) : String(time),
        },
        rightPriceScale: { borderColor: '#1F2937' },
      });

      const series = chart.addCandlestickSeries({
        upColor: '#10B981',
        downColor: '#F43F5E',
        borderUpColor: '#10B981',
        borderDownColor: '#F43F5E',
        wickUpColor: '#10B981',
        wickDownColor: '#F43F5E',
      });

      const sorted = [...bars].sort(
        (a, b) => new Date(a.open_time_utc).getTime() - new Date(b.open_time_utc).getTime()
      );
      series.setData(
        sorted.map((b) => ({
          time: Math.floor(new Date(b.open_time_utc).getTime() / 1000) as UTCTimestamp,
          open: b.open,
          high: b.high,
          low: b.low,
          close: b.close,
        }))
      );
      chart.timeScale().fitContent();

      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(() => {
          if (chart && el) chart.applyOptions({ width: el.clientWidth || 760 });
        });
        observer.observe(el);
      }
    } catch {
      // jsdom safe fallback
    }

    return () => {
      observer?.disconnect();
      chart?.remove();
    };
  }, [bars, height, timezone]);

  return (
    <div
      ref={ref}
      data-testid="lab-candlestick-chart"
      data-symbol={symbol}
      data-bars-count={bars.length}
      style={{ height }}
      className="w-full rounded-lg border border-[#1F2937] bg-[#0B0F17]"
    />
  );
};

export const LabEquityChart: React.FC<{
  points: EquityPoint[];
  timezone: DisplayTimezone;
  height?: number;
}> = ({ points, timezone, height = 280 }) => {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || points.length === 0) return;

    let chart: IChartApi | null = null;
    let observer: ResizeObserver | null = null;

    try {
      chart = createChart(el, {
        width: el.clientWidth || 760,
        height,
        layout: {
          background: { type: ColorType.Solid, color: '#0B0F17' },
          textColor: '#94A3B8',
          fontFamily: 'JetBrains Mono, ui-monospace, monospace',
          fontSize: 11,
        },
        grid: {
          vertLines: { color: '#1F2937' },
          horzLines: { color: '#1F2937' },
        },
        timeScale: {
          borderColor: '#1F2937',
          timeVisible: true,
          tickMarkFormatter: (time: Time) =>
            typeof time === 'number' ? formatChartTime(time, timezone) : String(time),
        },
        rightPriceScale: { borderColor: '#1F2937' },
      });

      const series = chart.addAreaSeries({
        lineColor: '#8B5CF6',
        topColor: 'rgba(139, 92, 246, 0.28)',
        bottomColor: 'rgba(139, 92, 246, 0.02)',
        lineWidth: 2,
      });

      const sorted = [...points].sort(
        (a, b) => new Date(a.ts_utc).getTime() - new Date(b.ts_utc).getTime()
      );
      series.setData(
        sorted.map((p) => ({
          time: Math.floor(new Date(p.ts_utc).getTime() / 1000) as UTCTimestamp,
          value: p.equity_acct,
        }))
      );
      chart.timeScale().fitContent();

      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(() => {
          if (chart && el) chart.applyOptions({ width: el.clientWidth || 760 });
        });
        observer.observe(el);
      }
    } catch {
      // jsdom safe fallback
    }

    return () => {
      observer?.disconnect();
      chart?.remove();
    };
  }, [height, points, timezone]);

  return (
    <div
      ref={ref}
      data-testid="lab-equity-chart"
      data-points-count={points.length}
      style={{ height }}
      className="w-full rounded-lg border border-[#1F2937] bg-[#0B0F17]"
    />
  );
};
