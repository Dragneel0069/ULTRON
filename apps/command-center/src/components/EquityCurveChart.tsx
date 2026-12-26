import React, { useEffect, useRef } from 'react';
import { ColorType, createChart, type IChartApi, type Time, type UTCTimestamp } from 'lightweight-charts';
import type { EquityPoint } from '../types/ultron';
import type { DisplayTimezone } from '../utils/timezone';
import { formatChartTime } from '../utils/timezone';

interface EquityCurveChartProps {
  points: EquityPoint[];
  timezone: DisplayTimezone;
  height?: number;
}

export const EquityCurveChart: React.FC<EquityCurveChartProps> = ({
  points,
  timezone,
  height = 300,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || points.length === 0) return;

    let chart: IChartApi | null = null;
    let observer: ResizeObserver | null = null;

    try {
      chart = createChart(container, {
        width: container.clientWidth || 700,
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

      const areaSeries = chart.addAreaSeries({
        lineColor: '#10B981',
        topColor: 'rgba(16, 185, 129, 0.28)',
        bottomColor: 'rgba(16, 185, 129, 0.02)',
        lineWidth: 2,
      });

      const sorted = [...points].sort(
        (a, b) => new Date(a.ts_utc).getTime() - new Date(b.ts_utc).getTime()
      );
      areaSeries.setData(
        sorted.map((pt) => ({
          time: Math.floor(new Date(pt.ts_utc).getTime() / 1000) as UTCTimestamp,
          value: pt.equity,
        }))
      );
      chart.timeScale().fitContent();

      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(() => {
          if (chart && container) {
            chart.applyOptions({ width: container.clientWidth || 700 });
          }
        });
        observer.observe(container);
      }
    } catch {
      // Safe fallback in jsdom
    }

    return () => {
      observer?.disconnect();
      chart?.remove();
    };
  }, [height, points, timezone]);

  return (
    <div
      ref={containerRef}
      data-testid="equity-curve-chart"
      data-points-count={points.length}
      style={{ height }}
      className="w-full rounded-lg border border-[#1F2937] bg-[#0B0F17]"
    />
  );
};
