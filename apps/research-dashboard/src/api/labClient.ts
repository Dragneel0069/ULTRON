import type {
  ApprovalAuditRecord,
  AuthUser,
  BacktestCreatePayload,
  BacktestResult,
  Bar,
  DataFeedState,
  DataQualityReport,
  DatasetManifest,
  ExperimentSummary,
  HoldoutSlice,
  RegistryState,
  SelfImprovementReport,
  ShadowEvaluationDTO,
  ShadowPositionDTO,
  ShadowStepPayload,
  StrategyCandidateMeta,
  StrategyVersionRecord,
  Timeframe,
  TrialRecord,
  ValidationSuiteResult,
} from '../types/lab';

export class LabApiError extends Error {
  readonly status: number;
  readonly isOffline: boolean;
  readonly isAuthError: boolean;

  constructor(message: string, status = 0, isOffline = false) {
    super(message);
    this.name = 'LabApiError';
    this.status = status;
    this.isOffline = isOffline;
    this.isAuthError = status === 401;
  }
}

export function getLabApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  return configured ? configured.replace(/\/+$/, '') : '';
}

export function isLocalDesktop(): boolean {
  return typeof document !== 'undefined' &&
    document.querySelector('meta[name="ultron-local-desktop"]')?.getAttribute('content') === 'true';
}

export class UltronLabApiClient {
  private token: string | null = null;
  private onUnauthorized: (() => void) | null = null;

  setToken(token: string | null): void {
    this.token = token;
    try {
      if (token) window.sessionStorage.setItem('ultron_cc_token', token);
      else window.sessionStorage.removeItem('ultron_cc_token');
    } catch {
      // Keep the in-memory session when storage is unavailable.
    }
  }

  getToken(): string | null {
    if (isLocalDesktop()) return null;
    try {
      return window.sessionStorage.getItem('ultron_cc_token');
    } catch {
      return this.token;
    }
  }

  setUnauthorizedHandler(handler: (() => void) | null): void {
    this.onUnauthorized = handler;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const url = `${getLabApiBaseUrl()}${path}`;
    const headers = new Headers(init.headers);
    if (!headers.has('Content-Type') && init.body && typeof init.body === 'string') {
      headers.set('Content-Type', 'application/json');
    }
    const token = this.getToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    let res: Response;
    try {
      res = await fetch(url, { ...init, headers, credentials: 'include' });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Network unreachable';
      throw new LabApiError(`ULTRON Lab API offline: ${msg}`, 0, true);
    }

    if (!res.ok) {
      let detail = res.statusText || `HTTP ${res.status}`;
      try {
        const body = (await res.json()) as { detail?: unknown; message?: string };
        if (typeof body.detail === 'string') detail = body.detail;
        else if (body.message) detail = body.message;
      } catch {
        // fallback to statusText
      }
      if (res.status === 401) {
        this.onUnauthorized?.();
      }
      throw new LabApiError(detail, res.status, res.status >= 502);
    }

    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }

  // Auth
  login(
    username: string,
    password: string
  ): Promise<{ access_token: string; token_type: string; expires_at_utc: string; user: AuthUser }> {
    return this.request('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
  }

  logout(): Promise<{ status: string; jti: string; ts_utc: string }> {
    return this.request('/api/v1/auth/logout', { method: 'POST' });
  }

  getMe(): Promise<AuthUser> {
    return this.request('/api/v1/auth/me');
  }

  // Datasets & Quality Audit (Page 2)
  async getDatasets(): Promise<DatasetManifest[]> {
    const res = await this.request<{ datasets: DatasetManifest[]; count: number }>(
      '/api/v1/market/datasets'
    );
    return res.datasets ?? [];
  }

  async getDatasetQuality(datasetId: string): Promise<DataQualityReport> {
    const res = await this.request<{ dataset: DatasetManifest; quality_report: DataQualityReport }>(
      `/api/v1/market/datasets/${encodeURIComponent(datasetId)}/quality`
    );
    return res.quality_report;
  }

  getBars(
    symbol: string,
    timeframe: Timeframe,
    limit = 300
  ): Promise<{ symbol: string; timeframe: Timeframe; feed_state: DataFeedState; bars: Bar[] }> {
    const qs = new URLSearchParams({ symbol, timeframe, limit: String(limit) });
    return this.request(`/api/v1/market/bars?${qs.toString()}`);
  }

  // Intelligence & Regimes (Pages 3, 4, 5)
  async getIntelligence(
    symbol: string,
    timeframe: Timeframe,
    structureParams?: {
      swing_radius?: number;
      equal_hl_tolerance_atr?: number;
      min_fvg_atr?: number;
    }
  ): Promise<{
    indicators: Record<string, unknown> | null;
    market_structure: Record<string, unknown> | null;
    regime: Record<string, unknown> | null;
  }> {
    const baseQs = new URLSearchParams({ symbol, timeframe });
    const structQs = new URLSearchParams({ symbol, timeframe });
    if (structureParams?.swing_radius !== undefined) {
      structQs.set('swing_radius', String(structureParams.swing_radius));
    }
    if (structureParams?.equal_hl_tolerance_atr !== undefined) {
      structQs.set('equal_hl_tolerance_atr', String(structureParams.equal_hl_tolerance_atr));
    }
    if (structureParams?.min_fvg_atr !== undefined) {
      structQs.set('min_fvg_atr', String(structureParams.min_fvg_atr));
    }

    const [indRes, strRes, regRes] = await Promise.allSettled([
      this.request<Record<string, unknown>>(`/api/v1/intelligence/indicators?${baseQs.toString()}`),
      this.request<Record<string, unknown>>(`/api/v1/intelligence/structure?${structQs.toString()}`),
      this.request<Record<string, unknown>>(`/api/v1/intelligence/regime?${baseQs.toString()}`),
    ]);

    for (const s of [indRes, strRes, regRes]) {
      if (s.status === 'rejected' && s.reason instanceof LabApiError) {
        if (s.reason.isOffline || s.reason.isAuthError) {
          throw s.reason;
        }
      }
    }

    return {
      indicators: indRes.status === 'fulfilled' ? indRes.value : null,
      market_structure: strRes.status === 'fulfilled' ? strRes.value : null,
      regime: regRes.status === 'fulfilled' ? regRes.value : null,
    };
  }

  // Strategy Library & Signals (Pages 6, 7)
  async getStrategies(): Promise<StrategyCandidateMeta[]> {
    const res = await this.request<{ strategies: StrategyCandidateMeta[]; count: number }>(
      '/api/v1/strategies'
    );
    return res.strategies ?? [];
  }

  async getSignals(symbol?: string): Promise<{
    signals: Array<Record<string, unknown>>;
    arbitration: Record<string, unknown> | null;
  }> {
    const qs = symbol ? `?${new URLSearchParams({ symbol }).toString()}` : '';
    const [sigRes, arbRes] = await Promise.all([
      this.request<{ signals: Array<Record<string, unknown>>; count: number }>(
        `/api/v1/signals${qs}`
      ),
      this.request<{ arbitration: Record<string, unknown> | null }>('/api/v1/signals/arbitration'),
    ]);
    return {
      signals: sigRes.signals ?? [],
      arbitration: arbRes.arbitration ?? null,
    };
  }

  // Backtests & Validation (Pages 8, 9, 11, 12, 13, 20)
  async getBacktests(): Promise<BacktestResult[]> {
    const res = await this.request<{ backtests: BacktestResult[]; count: number }>(
      '/api/v1/backtests'
    );
    return res.backtests ?? [];
  }

  getBacktest(backtestId: string): Promise<BacktestResult> {
    return this.request(`/api/v1/backtests/${encodeURIComponent(backtestId)}`);
  }

  runBacktest(payload: BacktestCreatePayload): Promise<BacktestResult> {
    return this.request('/api/v1/backtests', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  runValidationSuite(
    strategyId: string,
    symbol: string,
    timeframe: Timeframe,
    baseParams: Record<string, unknown> = {},
    paramGrid: Record<string, unknown[]> = {}
  ): Promise<ValidationSuiteResult> {
    return this.request('/api/v1/backtests/validate', {
      method: 'POST',
      body: JSON.stringify({
        strategy_id: strategyId,
        symbol,
        timeframe,
        base_params: baseParams,
        param_grid: paramGrid,
      }),
    });
  }

  async getHoldoutLocks(limit = 100): Promise<HoldoutSlice[]> {
    const res = await this.request<{ holdouts: HoldoutSlice[]; count: number }>(
      `/api/v1/backtests/holdouts?limit=${limit}`
    );
    return res.holdouts ?? [];
  }

  // Experiments, Optuna Sweeps & Self-Improvement (Pages 10, 14, 15)
  async getExperiments(): Promise<ExperimentSummary[]> {
    const res = await this.request<{ experiments: ExperimentSummary[]; count: number }>(
      '/api/v1/experiments'
    );
    const items = res.experiments ?? [];
    if (items.length === 0) return [];
    const hydrated = await Promise.all(
      items.slice(0, 5).map(async (exp) => {
        if (Array.isArray(exp.trials)) return exp;
        try {
          const tRes = await this.getExperimentTrials(exp.experiment_id);
          const completed = tRes.filter((t) => t.status === 'COMPLETED').length;
          const failed = tRes.filter((t) => t.status !== 'COMPLETED').length;
          return {
            ...exp,
            trials: tRes,
            total_trials: tRes.length,
            completed_trials: completed,
            failed_trials: failed,
          };
        } catch {
          return { ...exp, trials: [] };
        }
      })
    );
    return [...hydrated, ...items.slice(5)];
  }

  async getExperimentTrials(experimentId: string): Promise<TrialRecord[]> {
    const res = await this.request<{ experiment_id: string; trials: TrialRecord[]; count: number }>(
      `/api/v1/experiments/${encodeURIComponent(experimentId)}/trials`
    );
    return res.trials ?? [];
  }

  runOptimizationSweep(payload: {
    name: string;
    strategy_id: string;
    symbol: string;
    timeframe: Timeframe;
    n_trials: number;
    sweep_type?: 'grid' | 'optuna';
    param_space?: Record<string, unknown>;
  }): Promise<ExperimentSummary> {
    return this.request('/api/v1/experiments/sweep', {
      method: 'POST',
      body: JSON.stringify({
        name: payload.name,
        strategy_id: payload.strategy_id,
        symbol: payload.symbol,
        timeframe: payload.timeframe,
        n_trials: payload.n_trials,
        sweep_type: payload.sweep_type ?? 'optuna',
        ...(payload.param_space ? { param_space: payload.param_space } : {}),
      }),
    });
  }

  async getSelfImprovementCycles(): Promise<SelfImprovementReport[]> {
    const res = await this.request<{ cycles: SelfImprovementReport[]; count: number }>(
      '/api/v1/experiments/self-improvement/cycles'
    );
    return res.cycles ?? [];
  }

  runSelfImprovementCycle(
    strategyId: string,
    symbol = 'XAUUSD',
    timeframe: Timeframe = '1h'
  ): Promise<SelfImprovementReport> {
    return this.request('/api/v1/experiments/self-improvement/run', {
      method: 'POST',
      body: JSON.stringify({ strategy_id: strategyId, symbol, timeframe }),
    });
  }

  // Shadow Trading Monitor (Page 16)
  async getShadowPositions(versionId?: string): Promise<ShadowPositionDTO[]> {
    const qs = versionId ? `?${new URLSearchParams({ version_id: versionId }).toString()}` : '';
    const res = await this.request<{ positions: ShadowPositionDTO[]; count: number }>(
      `/api/v1/shadow/positions${qs}`
    );
    return res.positions ?? [];
  }

  async getShadowEvaluations(versionId?: string): Promise<ShadowEvaluationDTO[]> {
    const qs = versionId ? `?${new URLSearchParams({ version_id: versionId }).toString()}` : '';
    const res = await this.request<{ evaluations: ShadowEvaluationDTO[]; count: number }>(
      `/api/v1/shadow/evaluations${qs}`
    );
    return res.evaluations ?? [];
  }

  async stepShadowEvaluation(payload: ShadowStepPayload): Promise<ShadowEvaluationDTO> {
    const res = await this.request<{ evaluation: ShadowEvaluationDTO }>('/api/v1/shadow/step', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return res.evaluation;
  }

  // Strategy Registry & Champion-Challenger (Pages 17, 18)
  async getRegistryVersions(strategyId?: string): Promise<{
    versions: StrategyVersionRecord[];
    approvals: ApprovalAuditRecord[];
  }> {
    const qs = strategyId ? `?${new URLSearchParams({ strategy_id: strategyId }).toString()}` : '';
    const res = await this.request<{ versions: StrategyVersionRecord[]; count: number }>(
      `/api/v1/registry/versions${qs}`
    );
    const versions = res.versions ?? [];
    const approvalBatches = await Promise.all(
      versions.slice(0, 10).map((v) =>
        this.request<{ version_id: string; approvals: ApprovalAuditRecord[]; count: number }>(
          `/api/v1/registry/versions/${encodeURIComponent(v.version_id)}/approvals`
        )
          .then((r) => r.approvals ?? [])
          .catch(() => [] as ApprovalAuditRecord[])
      )
    );
    return {
      versions,
      approvals: approvalBatches.flat(),
    };
  }

  async transitionRegistryVersion(
    versionId: string,
    targetState: RegistryState,
    rationale: string
  ): Promise<StrategyVersionRecord> {
    const res = await this.request<{ version: StrategyVersionRecord }>(
      `/api/v1/registry/versions/${encodeURIComponent(versionId)}/transition`,
      {
        method: 'POST',
        body: JSON.stringify({ target_state: targetState, rationale }),
      }
    );
    return res.version;
  }

  async rollbackRegistryVersion(
    versionId: string,
    rationale: string
  ): Promise<StrategyVersionRecord> {
    const res = await this.request<{ version: StrategyVersionRecord }>(
      `/api/v1/registry/versions/${encodeURIComponent(versionId)}/rollback`,
      {
        method: 'POST',
        body: JSON.stringify({ rationale }),
      }
    );
    return res.version;
  }

  // AI Research & Prompt Lab (Page 19)
  async getAiResearchReports(symbol?: string): Promise<{
    reports: Array<Record<string, unknown>>;
    gateway?: Record<string, unknown>;
  }> {
    const qs = symbol ? `?${new URLSearchParams({ symbol }).toString()}` : '';
    const [runsRes, statusRes] = await Promise.all([
      this.request<{ runs: Array<Record<string, unknown>>; count: number }>(
        `/api/v1/agents/runs${qs}`
      ),
      this.request<{ agent_ids: string[]; agent_count: number; gateway: Record<string, unknown> }>(
        '/api/v1/agents/status'
      ).catch(() => null),
    ]);
    return {
      reports: runsRes.runs ?? [],
      gateway: statusRes?.gateway,
    };
  }

  // Research Reports (Page 21 — POST /generate & GET /export?format=...)
  generateReportJson(payload: {
    title?: string;
    include_backtests?: boolean;
    include_registry?: boolean;
  }): Promise<Record<string, unknown>> {
    return this.request('/api/v1/reports/generate', {
      method: 'POST',
      body: JSON.stringify({
        title: payload.title || 'ULTRON Quantitative Ecosystem Report',
        include_backtests: payload.include_backtests ?? true,
        include_registry: payload.include_registry ?? true,
      }),
    });
  }

  async exportReport(
    format: 'csv' | 'json' | 'html' | 'pdf',
    title?: string
  ): Promise<{ blob: Blob; filename: string; contentType: string }> {
    const qs = new URLSearchParams({ format });
    if (title) qs.set('title', title);
    const url = `${getLabApiBaseUrl()}/api/v1/reports/export?${qs.toString()}`;
    const headers = new Headers();
    const token = this.getToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    let res: Response;
    try {
      res = await fetch(url, {
        method: 'GET',
        headers,
        credentials: 'include',
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Network unreachable';
      throw new LabApiError(`Report export failed: ${msg}`, 0, true);
    }

    if (!res.ok) {
      if (res.status === 401) {
        this.onUnauthorized?.();
      }
      throw new LabApiError(`Report export failed (${res.status})`, res.status, res.status >= 502);
    }

    const blob = await res.blob();
    return {
      blob,
      filename: `ultron_report.${format}`,
      contentType: res.headers.get('Content-Type') || `application/${format}`,
    };
  }
}

export const labApi = new UltronLabApiClient();
