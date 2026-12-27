import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Layers, Play, RefreshCw } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { CandlestickChart } from '../components/CandlestickChart';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { FeedStateBadge } from '../components/StatusBadges';
import {
  CLOSED_UNIVERSE_SYMBOLS,
  SUPPORTED_TIMEFRAMES,
  type Bar,
  type DataFeedState,
  type MarketStructureSnapshot,
  type Mt5BrokerSpec,
  type Mt5ChartQuote,
  type Mt5MarketWatch,
  type Mt5Terminal,
  type Timeframe,
} from '../types/ultron';
import { formatPrice } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const LiveChartsPage: React.FC = () => {
  const {
    timezone,
    selectedSymbol,
    setSelectedSymbol,
    selectedTimeframe,
    setSelectedTimeframe,
    operatingMode,
    localDesktop,
  } = useAppContext();

  const [bars, setBars] = useState<Bar[]>([]);
  const [feedState, setFeedState] = useState<DataFeedState>('OFFLINE');
  const [structure, setStructure] = useState<MarketStructureSnapshot | null>(null);
  const [showOverlays, setShowOverlays] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);
  const [stepping, setStepping] = useState(false);
  const [source, setSource] = useState<'MT5_DEMO' | 'WORKSPACE'>(
    localDesktop && operatingMode !== 'HISTORICAL_REPLAY' ? 'MT5_DEMO' : 'WORKSPACE'
  );
  const [watch, setWatch] = useState<Mt5MarketWatch | null>(null);
  const [terminals, setTerminals] = useState<Mt5Terminal[]>([]);
  const [terminalId, setTerminalId] = useState('');
  const [chosenVariant, setChosenVariant] = useState<Record<string, string>>({});
  const [brokerSpec, setBrokerSpec] = useState<Mt5BrokerSpec | null>(null);
  const [quote, setQuote] = useState<Mt5ChartQuote | null>(null);
  const requestId = useRef(0);
  const useMt5 = source === 'MT5_DEMO';
  const symbols = useMt5 ? watch?.symbols ?? [] : CLOSED_UNIVERSE_SYMBOLS;

  const loadChart = useCallback(async (showLoading = true) => {
    const id = ++requestId.current;
    if (showLoading) setLoading(true);
    setError(null);
    try {
      if (useMt5) {
        const available = await apiClient.getMt5Terminals();
        if (id !== requestId.current) return;
        setTerminals(available);
        const currentWatch = await apiClient.getMt5MarketWatch(terminalId || undefined);
        if (id !== requestId.current) return;
        setWatch(currentWatch);
        const symbol = currentWatch.symbols.includes(selectedSymbol)
          ? selectedSymbol
          : currentWatch.symbols[0];
        if (!symbol) {
          setBars([]);
          setStructure(null);
          setQuote(null);
          setBrokerSpec(null);
          setFeedState('OFFLINE');
          return;
        }
        if (symbol !== selectedSymbol) {
          setSelectedSymbol(symbol);
          return;
        }
        const variants = currentWatch.variants[symbol] ?? [];
        const remembered = chosenVariant[`${currentWatch.terminal_id}:${symbol}`];
        const variant = remembered && variants.includes(remembered) ? remembered : currentWatch.defaults[symbol];
        if (!variant) {
          setBars([]);
          setStructure(null);
          setQuote(null);
          setBrokerSpec(null);
          setFeedState('OFFLINE');
          return;
        }
        const result = await apiClient.getMt5Chart(symbol, selectedTimeframe, currentWatch.terminal_id, variant, currentWatch.connection_id);
        if (id !== requestId.current) return;
        setBars((previous) => JSON.stringify(previous) === JSON.stringify(result.bars) ? previous : result.bars);
        setFeedState(result.feed_state);
        setStructure((previous) => JSON.stringify(previous) === JSON.stringify(result.market_structure) ? previous : result.market_structure);
        setQuote(result.quote);
        setBrokerSpec(result.broker_spec);
      } else {
        const [barsRes, intelRes] = await Promise.all([
          apiClient.getBars(selectedSymbol, selectedTimeframe, 300),
          apiClient.getIntelligence(selectedSymbol, selectedTimeframe).catch(() => null),
        ]);
        if (id !== requestId.current) return;
        setBars(barsRes.bars ?? []);
        setFeedState(barsRes.feed_state ?? 'OFFLINE');
        setStructure(intelRes?.market_structure ?? null);
        setQuote(null);
        setBrokerSpec(null);
      }
    } catch (err) {
      if (id !== requestId.current) return;
      const apiErr = err instanceof ApiError ? err : null;
      setBars([]);
      setStructure(null);
      setQuote(null);
      setBrokerSpec(null);
      setWatch(null);
      setFeedState('OFFLINE');
      setError({
        message: err instanceof Error ? err.message : 'Unable to fetch market bars',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [selectedSymbol, selectedTimeframe, setSelectedSymbol, useMt5, terminalId, chosenVariant]);

  useEffect(() => {
    void loadChart();
    const timer = useMt5 ? window.setInterval(() => void loadChart(false), 15000) : undefined;
    return () => {
      requestId.current += 1;
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [loadChart, useMt5]);

  const handleReplayStep = async () => {
    setStepping(true);
    try {
      await apiClient.stepReplay([selectedSymbol], selectedTimeframe, false);
      await loadChart();
    } catch {
      // handled in reload
    } finally {
      setStepping(false);
    }
  };

  const variants = watch?.variants[selectedSymbol] ?? [];
  const variantKey = watch ? `${watch.terminal_id}:${selectedSymbol}` : '';
  const selectedVariant = variants.includes(chosenVariant[variantKey])
    ? chosenVariant[variantKey]
    : watch?.defaults[selectedSymbol] ?? '';
  const latestBar = bars.length > 0 ? bars[bars.length - 1] : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Live &amp; Replay Charts</h1>
          <p className="text-xs text-slate-400">
            Zero-lookahead candlestick OHLCV + volume + causal market structure overlays
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {localDesktop && (
            <select
              aria-label="Chart data source"
              value={source}
              onChange={(e) => setSource(e.target.value as 'MT5_DEMO' | 'WORKSPACE')}
              className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs"
            >
              <option value="MT5_DEMO">MT5 demo</option>
              <option value="WORKSPACE">Workspace / replay</option>
            </select>
          )}
          {useMt5 && (terminals.length > 1 || terminalId) && (
            <select aria-label="MT5 terminal" value={terminalId}
              onChange={(e) => setTerminalId(e.target.value)}
              className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs">
              <option value="">Auto-detect demo terminal</option>
              {terminalId && !terminals.some((item) => item.id === terminalId) && <option value={terminalId}>Selected terminal unavailable</option>}
              {terminals.map((item) => <option key={item.id} value={item.id} disabled={item.ambiguous}>{item.label}{item.ambiguous ? ' (duplicate)' : ''}</option>)}
            </select>
          )}
          <select
            aria-label="Select symbol"
            data-testid="chart-symbol-select"
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono text-slate-100"
          >
            {symbols.map((sym) => (
              <option key={sym} value={sym}>
                {sym}
              </option>
            ))}
          </select>

          {useMt5 && variants.length > 1 && (
            <select aria-label="Broker symbol" value={selectedVariant}
              onChange={(e) => setChosenVariant((previous) => ({ ...previous, [variantKey]: e.target.value }))}
              className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs">
              <option value="">Select broker symbol</option>
              {variants.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          )}
          <select
            aria-label="Select timeframe"
            data-testid="chart-timeframe-select"
            value={selectedTimeframe}
            onChange={(e) => setSelectedTimeframe(e.target.value as Timeframe)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono text-slate-100"
          >
            {SUPPORTED_TIMEFRAMES.map((tf) => (
              <option key={tf} value={tf}>
                {tf}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setShowOverlays((v) => !v)}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded border ${
              showOverlays
                ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                : 'bg-[#111827] text-slate-300 border-[#1F2937]'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            Structure Overlays
          </button>

          {!useMt5 && operatingMode === 'HISTORICAL_REPLAY' && (
            <button
              type="button"
              onClick={() => void handleReplayStep()}
              disabled={stepping}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded bg-sky-600/20 text-sky-300 border border-sky-500/40 hover:bg-sky-600/30 disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              Step Replay
            </button>
          )}

          <button
            type="button"
            onClick={() => void loadChart()}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] text-slate-200 hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Reload
          </button>
        </div>
      </div>

      {useMt5 && (
        <div className="rounded-lg bg-[#111827] border border-[#1F2937] px-4 py-3 text-xs text-slate-300 space-y-1">
          <p className="font-semibold text-slate-100">
            {watch && !error ? 'MT5 demo · Market Watch synced' : 'MT5 demo · connection pending / unavailable'}
          </p>
          <p>Closed broker candles, refreshed every 15 seconds. Trading remains in the configured Core mode.</p>
          {watch && !error && (
            <p>{watch.server} · {watch.symbols.length} supported instruments · Updated {formatTimestamp(watch.checked_at_utc, timezone)}</p>
          )}
          {watch && watch.excluded.length > 0 && (
            <p className="text-amber-300">Outside ULTRON's Forex &amp; Gold universe: {watch.excluded.join(', ')}</p>
          )}
          {watch && variants.length > 1 && !selectedVariant && <p className="text-amber-300">Select the intended broker symbol variant.</p>}
          {brokerSpec && (
            <p>Broker instrument: {brokerSpec.broker_symbol} · {brokerSpec.digits} decimals ·
              Contract {brokerSpec.contract_size ?? 'unavailable'} · Lot step {brokerSpec.volume_step ?? 'unavailable'}</p>
          )}
          {quote && (
            <p className="font-mono">
              Last MT5 tick · Bid {brokerSpec ? quote.bid.toFixed(brokerSpec.digits) : formatPrice(quote.bid, selectedSymbol)} · Ask {brokerSpec ? quote.ask.toFixed(brokerSpec.digits) : formatPrice(quote.ask, selectedSymbol)}
              {' · '}{formatTimestamp(quote.ts_utc, timezone)}
              {quote.age_seconds > 60 ? ' · Stale / last available quote' : ''}
            </p>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-4 px-4 py-2.5 rounded-lg bg-[#111827] border border-[#1F2937] text-xs font-mono tabular-nums">
        <FeedStateBadge state={feedState} />
        <span className="text-slate-300 font-semibold">{selectedSymbol}</span>
        {latestBar && (
          <>
            <span className="text-slate-400">
              O: <strong className="text-slate-100">{formatPrice(latestBar.open, selectedSymbol)}</strong>
            </span>
            <span className="text-slate-400">
              H: <strong className="text-emerald-400">{formatPrice(latestBar.high, selectedSymbol)}</strong>
            </span>
            <span className="text-slate-400">
              L: <strong className="text-rose-400">{formatPrice(latestBar.low, selectedSymbol)}</strong>
            </span>
            <span className="text-slate-400">
              C: <strong className="text-slate-100">{formatPrice(latestBar.close, selectedSymbol)}</strong>
            </span>
            <span className="text-slate-400">
              Spread: <strong className="text-amber-300">{latestBar.spread_pips.toFixed(1)} pips</strong>
            </span>
          </>
        )}
      </div>

      {loading && <LoadingState message={`Loading ${selectedSymbol} ${selectedTimeframe} OHLCV bars...`} />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadChart()}
        />
      )}
      {!loading && !error && bars.length === 0 && (
        <EmptyState
          title="No Bars Available"
          description={`No historical or live bars found for ${selectedSymbol} (${selectedTimeframe}).`}
        />
      )}
      {!loading && !error && bars.length > 0 && (
        <CandlestickChart
          symbol={selectedSymbol}
          precision={brokerSpec?.digits}
          bars={bars}
          structure={structure}
          showStructureOverlays={showOverlays}
          timezone={timezone}
        />
      )}
    </div>
  );
};
