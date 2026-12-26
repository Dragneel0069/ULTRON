import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { CLOSED_UNIVERSE_SYMBOLS } from '../types/lab';

export const MarketStructureLabPage: React.FC = () => {
  const { selectedSymbol, setSelectedSymbol, selectedTimeframe } = useLabContext();
  const [swingRadius, setSwingRadius] = useState(2);
  const [eqToleranceAtr, setEqToleranceAtr] = useState(0.25);
  const [minFvgAtr, setMinFvgAtr] = useState(0.15);
  const [snapshot, setSnapshot] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await labApi.getIntelligence(selectedSymbol, selectedTimeframe, {
        swing_radius: swingRadius,
        equal_hl_tolerance_atr: eqToleranceAtr,
        min_fvg_atr: minFvgAtr,
      });
      setSnapshot(res.market_structure);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load market structure',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol, selectedTimeframe, swingRadius, eqToleranceAtr, minFvgAtr]);

  useEffect(() => {
    void load();
  }, [load]);

  const swings = Array.isArray(snapshot?.swings) ? snapshot.swings : [];
  const breaks = Array.isArray(snapshot?.structure_breaks) ? snapshot.structure_breaks : [];
  const fvgs = Array.isArray(snapshot?.fair_value_gaps) ? snapshot.fair_value_gaps : [];
  const sweeps = Array.isArray(snapshot?.liquidity_sweeps) ? snapshot.liquidity_sweeps : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Market Structure &amp; Liquidity Lab</h1>
          <p className="text-xs text-slate-400">
            Configurable causal swing pivots (confirmed at i + R), BOS/CHoCH, equal highs/lows, sweeps, and FVGs
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Structure lab symbol"
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Recalculate
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 p-4 rounded-lg bg-[#111827] border border-[#1F2937] text-xs">
        <label className="space-y-1">
          <span className="text-slate-400 block">Swing Radius (R)</span>
          <input
            type="number"
            data-testid="structure-swing-radius"
            min={1}
            max={10}
            value={swingRadius}
            onChange={(e) => setSwingRadius(Math.max(1, Math.min(10, Number(e.target.value) || 2)))}
            className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
          />
        </label>
        <label className="space-y-1">
          <span className="text-slate-400 block">Equal H/L Tolerance (ATR)</span>
          <input
            type="number"
            data-testid="structure-eq-tolerance"
            step="0.05"
            min={0.01}
            max={2.0}
            value={eqToleranceAtr}
            onChange={(e) => setEqToleranceAtr(Math.max(0.01, Math.min(2.0, Number(e.target.value) || 0.25)))}
            className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
          />
        </label>
        <label className="space-y-1">
          <span className="text-slate-400 block">Min FVG Size (ATR)</span>
          <input
            type="number"
            data-testid="structure-min-fvg"
            step="0.05"
            min={0}
            max={2.0}
            value={minFvgAtr}
            onChange={(e) => setMinFvgAtr(Math.max(0, Math.min(2.0, Number(e.target.value) || 0)))}
            className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
          />
        </label>
      </div>

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void load()}
        />
      )}
      {!loading && !error && !snapshot && (
        <LabEmptyState title="No Structure Snapshot" description="Market structure data unavailable." />
      )}
      {!loading && !error && snapshot && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs font-mono">
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Confirmed Swings</span>
            <strong className="text-xl text-slate-100">{swings.length}</strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">BOS / CHoCH</span>
            <strong className="text-xl text-emerald-400">{breaks.length}</strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Fair Value Gaps</span>
            <strong className="text-xl text-violet-300">{fvgs.length}</strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Liquidity Sweeps</span>
            <strong className="text-xl text-amber-300">{sweeps.length}</strong>
          </div>
        </div>
      )}
    </div>
  );
};
