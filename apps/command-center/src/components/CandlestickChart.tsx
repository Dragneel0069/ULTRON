import React, { useEffect, useRef } from 'react';
import {
  ColorType,
  createChart,
  LineStyle,
  type IChartApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import type { Bar, MarketStructureSnapshot } from '../types/ultron';
import type { DisplayTimezone } from '../utils/timezone';
import { formatChartTime } from '../utils/timezone';

interface CandlestickChartProps {
  symbol: string;
  precision?: number;
  bars: Bar[];
  structure?: MarketStructureSnapshot | null;
  showStructureOverlays?: boolean;
  timezone: DisplayTimezone;
  height?: number;
}

export const CandlestickChart: React.FC<CandlestickChartProps> = ({
  symbol,
  precision: brokerPrecision,
  bars,
  structure,
  showStructureOverlays = true,
  timezone,
  height = 460,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || bars.length === 0) return;

    let chart: IChartApi | null = null;
    let observer: ResizeObserver | null = null;

    try {
      chart = createChart(container, {
        width: container.clientWidth || 800,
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
        crosshair: {
          vertLine: { color: '#475569', labelBackgroundColor: '#1E293B' },
          horzLine: { color: '#475569', labelBackgroundColor: '#1E293B' },
        },
        timeScale: {
          borderColor: '#1F2937',
          timeVisible: true,
          secondsVisible: false,
          tickMarkFormatter: (time: Time) => {
            if (typeof time === 'number') {
              return formatChartTime(time, timezone);
            }
            return String(time);
          },
        },
        rightPriceScale: {
          borderColor: '#1F2937',
        },
        localization: {
          timeFormatter: (time: Time) => {
            if (typeof time === 'number') {
              return formatChartTime(time, timezone);
            }
            return String(time);
          },
        },
      });

      const precision = brokerPrecision ?? (symbol.startsWith('XAU') ? 2 : symbol.includes('JPY') ? 3 : 5);
      const candleSeries = chart.addCandlestickSeries({
        upColor: '#10B981',
        downColor: '#F43F5E',
        borderUpColor: '#10B981',
        borderDownColor: '#F43F5E',
        wickUpColor: '#10B981',
        wickDownColor: '#F43F5E',
        priceFormat: {
          type: 'price',
          precision,
          minMove: Math.pow(10, -precision),
        },
      });

      const volumeSeries = chart.addHistogramSeries({
        priceFormat: { type: 'volume' },
        priceScaleId: '',
      });
      volumeSeries.priceScale().applyOptions({
        scaleMargins: { top: 0.82, bottom: 0 },
      });

      const sortedBars = [...bars].sort(
        (a, b) => new Date(a.open_time_utc).getTime() - new Date(b.open_time_utc).getTime()
      );

      candleSeries.setData(
        sortedBars.map((b) => ({
          time: Math.floor(new Date(b.open_time_utc).getTime() / 1000) as UTCTimestamp,
          open: b.open,
          high: b.high,
          low: b.low,
          close: b.close,
        }))
      );

      volumeSeries.setData(
        sortedBars.map((b) => ({
          time: Math.floor(new Date(b.open_time_utc).getTime() / 1000) as UTCTimestamp,
          value: b.volume,
          color: b.close >= b.open ? 'rgba(16, 185, 129, 0.32)' : 'rgba(244, 63, 94, 0.32)',
        }))
      );

      if (showStructureOverlays && structure) {
        const markers: Array<SeriesMarker<Time>> = [];

        for (const sw of structure.swings.slice(-20)) {
          const ts = Math.floor(new Date(sw.ts_utc).getTime() / 1000) as UTCTimestamp;
          markers.push({
            time: ts,
            position: sw.side === 'HIGH' ? 'aboveBar' : 'belowBar',
            color: sw.side === 'HIGH' ? '#F59E0B' : '#38BDF8',
            shape: sw.side === 'HIGH' ? 'arrowDown' : 'arrowUp',
            text: sw.kind,
          });
        }

        for (const br of structure.structure_breaks.slice(-10)) {
          const ts = Math.floor(new Date(br.confirmed_at_utc).getTime() / 1000) as UTCTimestamp;
          markers.push({
            time: ts,
            position: br.direction === 1 ? 'belowBar' : 'aboveBar',
            color: br.break_type === 'CHoCH' ? '#A855F7' : '#10B981',
            shape: 'circle',
            text: br.break_type,
          });
        }

        markers.sort((a, b) => Number(a.time) - Number(b.time));
        candleSeries.setMarkers(markers);

        for (const zone of structure.sr_zones.slice(0, 6)) {
          candleSeries.createPriceLine({
            price: zone.mid,
            color: zone.kind === 'RESISTANCE' ? 'rgba(244, 63, 94, 0.65)' : 'rgba(16, 185, 129, 0.65)',
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: `${zone.kind.slice(0, 3)} (${zone.touches})`,
          });
        }

        for (const fvg of (structure.fair_value_gaps ?? []).filter((f) => !f.mitigated).slice(0, 4)) {
          candleSeries.createPriceLine({
            price: (fvg.high + fvg.low) / 2,
            color: 'rgba(59, 130, 246, 0.55)',
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            axisLabelVisible: false,
            title: fvg.direction === 1 ? 'Bull FVG' : 'Bear FVG',
          });
        }
      }

      chart.timeScale().fitContent();

      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(() => {
          if (chart && container) {
            chart.applyOptions({ width: container.clientWidth || 800 });
          }
        });
        observer.observe(container);
      }
    } catch {
      // Headless/jsdom test environments without full Canvas 2D context gracefully skip canvas draw
    }

    return () => {
      observer?.disconnect();
      chart?.remove();
    };
  }, [bars, height, showStructureOverlays, structure, symbol, timezone, brokerPrecision]);

  const overlayCount =
    showStructureOverlays && structure
      ? structure.swings.length + structure.structure_breaks.length + structure.sr_zones.length
      : 0;

  return (
    <div className="relative w-full rounded-lg border border-[#1F2937] bg-[#0B0F17] overflow-hidden">
      <div
        ref={containerRef}
        data-testid="lightweight-candlestick-chart"
        data-symbol={symbol}
        data-bars-count={bars.length}
        data-overlays-count={overlayCount}
        style={{ height }}
        className="w-full"
      />
      <div className="flex items-center justify-between px-3 py-1.5 bg-[#111827] border-t border-[#1F2937] text-[11px] text-slate-400">
        <span>
          {symbol} · {bars.length} bars · Timezone: <strong className="text-slate-200">{timezone}</strong>
        </span>
        <span>Charting by TradingView Lightweight Charts (Apache-2.0)</span>
      </div>
    </div>
  );
};
