import type {
  AgentReport,
  ArbitrationBatchResult,
  AuthUser,
  Bar,
  CalendarBlackoutWindow,
  DataFeedState,
  EconomicCalendarEvent,
  EquityPoint,
  FeedStatusResponse,
  ForexIntelligenceSnapshot,
  GoldIntelligenceSnapshot,
  IndicatorSnapshot,
  InstrumentSpec,
  IntelligenceBundle,
  JournalEntry,
  KillSwitchState,
  LLMGatewayStatus,
  ManualOrderPayload,
  MarketStructureSnapshot,
  Mt5ChartResponse,
  Mt5MarketWatch,
  Mt5Terminal,
  OperatingMode,
  OrderRecord,
  OrderStatus,
  PortfolioSummary,
  PositionRecord,
  ReadinessResponse,
  RegimeState,
  RiskDecision,
  RiskDrawdownResponse,
  RiskExposureResponse,
  RiskLimitsResponse,
  RiskStatusSnapshot,
  SettingsPayload,
  Signal,
  SystemHealthResponse,
  Timeframe,
} from '../types/ultron';

export class ApiError extends Error {
  readonly status: number;
  readonly isOffline: boolean;
  readonly isAuthError: boolean;
  readonly detail: string;

  constructor(message: string, status = 0, isOffline = false, detail = '') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.isOffline = isOffline;
    this.isAuthError = status === 401;
    this.detail = detail || message;
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (!configured) return '';
  return configured.replace(/\/+$/, '');
}

export function isLocalDesktop(): boolean {
  return typeof document !== 'undefined' &&
    document.querySelector('meta[name="ultron-local-desktop"]')?.getAttribute('content') === 'true';
}

export class UltronApiClient {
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
    const url = `${getApiBaseUrl()}${path}`;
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
      res = await fetch(url, {
        ...init,
        headers,
        credentials: 'include',
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Network unreachable';
      throw new ApiError(`Backend API offline: ${msg}`, 0, true, msg);
    }

    if (!res.ok) {
      let detail = res.statusText || `HTTP ${res.status}`;
      try {
        const body = (await res.json()) as { detail?: unknown; message?: string };
        if (typeof body.detail === 'string') {
          detail = body.detail;
        } else if (body.message) {
          detail = body.message;
        } else if (body.detail) {
          detail = JSON.stringify(body.detail);
        }
      } catch {
        // Keep HTTP statusText when body is not JSON
      }
      if (res.status === 401) {
        this.onUnauthorized?.();
      }
      throw new ApiError(detail, res.status, res.status >= 502, detail);
    }

    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  // Auth & RBAC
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

  // Health & Feed Status
  getHealth(): Promise<SystemHealthResponse> {
    return this.request('/api/v1/health');
  }

  getReadiness(): Promise<ReadinessResponse> {
    return this.request('/api/v1/health/ready');
  }

  getFeedStatus(): Promise<FeedStatusResponse> {
    return this.request('/api/v1/market/feed-status');
  }

  // Market Data
  async getInstruments(): Promise<InstrumentSpec[]> {
    const res = await this.request<{ instruments: InstrumentSpec[]; count: number }>(
      '/api/v1/market/instruments'
    );
    return res.instruments ?? [];
  }

  getBars(
    symbol: string,
    timeframe: Timeframe,
    limit = 300,
    startUtc?: string,
    endUtc?: string
  ): Promise<{
    symbol: string;
    timeframe: Timeframe;
    feed_state: DataFeedState;
    display_timezone?: string;
    bars: Bar[];
    count?: number;
  }> {
    const qs = new URLSearchParams({ symbol, timeframe, limit: String(limit) });
    if (startUtc) qs.set('start_utc', startUtc);
    if (endUtc) qs.set('end_utc', endUtc);
    return this.request(`/api/v1/market/bars?${qs.toString()}`);
  }

  async getMt5Terminals(): Promise<Mt5Terminal[]> {
    const response = await this.request<{ terminals: Mt5Terminal[] }>('/api/v1/desktop/mt5/terminals');
    return response.terminals;
  }

  getMt5MarketWatch(terminalId?: string): Promise<Mt5MarketWatch> {
    const qs = terminalId ? `?terminal_id=${encodeURIComponent(terminalId)}` : '';
    return this.request(`/api/v1/desktop/mt5/market-watch${qs}`);
  }

  getMt5Chart(symbol: string, timeframe: Timeframe, terminalId?: string, brokerSymbol?: string, connectionId?: string): Promise<Mt5ChartResponse> {
    const qs = new URLSearchParams({ symbol, timeframe, count: '300' });
    if (terminalId) qs.set('terminal_id', terminalId);
    if (brokerSymbol) qs.set('broker_symbol', brokerSymbol);
    if (connectionId) qs.set('connection_id', connectionId);
    return this.request(`/api/v1/desktop/mt5/chart?${qs.toString()}`);
  }

  stepReplay(
    symbols?: string[],
    timeframe: Timeframe = '1h',
    runAi = false
  ): Promise<{ status: string; step: Record<string, unknown> | null }> {
    return this.request('/api/v1/market/replay/step', {
      method: 'POST',
      body: JSON.stringify({
        symbols: symbols && symbols.length > 0 ? symbols : null,
        timeframe,
        run_ai: runAi,
      }),
    });
  }

  // Quantitative Intelligence
  async getIntelligence(symbol: string, timeframe: Timeframe): Promise<IntelligenceBundle> {
    const qs = new URLSearchParams({ symbol, timeframe }).toString();
    const tfQs = new URLSearchParams({ timeframe }).toString();

    const [indRes, strRes, regRes, fxRes, goldRes] = await Promise.allSettled([
      this.request<IndicatorSnapshot>(`/api/v1/intelligence/indicators?${qs}`),
      this.request<MarketStructureSnapshot>(`/api/v1/intelligence/structure?${qs}`),
      this.request<RegimeState>(`/api/v1/intelligence/regime?${qs}`),
      this.request<ForexIntelligenceSnapshot>(`/api/v1/intelligence/forex?${tfQs}`),
      symbol.toUpperCase() === 'XAUUSD'
        ? this.request<GoldIntelligenceSnapshot>(`/api/v1/intelligence/gold?${tfQs}`)
        : Promise.resolve(null),
    ]);

    for (const settled of [indRes, strRes, regRes]) {
      if (settled.status === 'rejected' && settled.reason instanceof ApiError) {
        if (settled.reason.isOffline || settled.reason.isAuthError) {
          throw settled.reason;
        }
      }
    }

    return {
      symbol: symbol.toUpperCase(),
      timeframe,
      feed_state: 'FIXTURE',
      indicators: indRes.status === 'fulfilled' ? indRes.value : null,
      market_structure: strRes.status === 'fulfilled' ? strRes.value : null,
      regime: regRes.status === 'fulfilled' ? regRes.value : null,
      forex_intel: fxRes.status === 'fulfilled' ? fxRes.value : null,
      gold_intel: goldRes.status === 'fulfilled' ? goldRes.value : null,
    };
  }

  // AI Analysis (17 Logical Agents)
  async getAgentReports(
    symbol?: string
  ): Promise<{ reports: AgentReport[]; gateway: LLMGatewayStatus | null }> {
    const qs = symbol ? `?${new URLSearchParams({ symbol }).toString()}` : '';
    const [runsRes, statusRes] = await Promise.all([
      this.request<{ runs: AgentReport[]; count: number }>(`/api/v1/agents/runs${qs}`),
      this.request<{ agent_ids: string[]; agent_count: number; gateway: LLMGatewayStatus }>(
        '/api/v1/agents/status'
      ),
    ]);
    return {
      reports: runsRes.runs ?? [],
      gateway: statusRes.gateway ?? null,
    };
  }

  async runAgentAnalysis(
    symbol: string,
    timeframe: Timeframe
  ): Promise<{ run_id: string; reports: AgentReport[]; gateway: LLMGatewayStatus | null }> {
    const [runRes, statusRes] = await Promise.all([
      this.request<{
        run_id: string;
        symbol: string;
        timeframe: Timeframe;
        completed: boolean;
        reports: Record<string, AgentReport> | AgentReport[];
      }>('/api/v1/agents/run', {
        method: 'POST',
        body: JSON.stringify({ symbol, timeframe }),
      }),
      this.request<{ agent_ids: string[]; agent_count: number; gateway: LLMGatewayStatus }>(
        '/api/v1/agents/status'
      ).catch(() => null),
    ]);

    const normalizedReports = Array.isArray(runRes.reports)
      ? runRes.reports
      : Object.values(runRes.reports ?? {});

    return {
      run_id: runRes.run_id,
      reports: normalizedReports,
      gateway: statusRes?.gateway ?? null,
    };
  }

  // Signals & Arbitration
  async getSignals(
    symbol?: string
  ): Promise<{ signals: Signal[]; arbitration: ArbitrationBatchResult | null }> {
    const qs = symbol ? `?${new URLSearchParams({ symbol }).toString()}` : '';
    const [sigRes, arbRes] = await Promise.all([
      this.request<{ signals: Signal[]; count: number }>(`/api/v1/signals${qs}`),
      this.request<{ arbitration: ArbitrationBatchResult | null }>('/api/v1/signals/arbitration'),
    ]);
    return {
      signals: sigRes.signals ?? [],
      arbitration: arbRes.arbitration ?? null,
    };
  }

  // Positions & Orders
  async getPositions(status?: string): Promise<PositionRecord[]> {
    const qs = status ? `?${new URLSearchParams({ status }).toString()}` : '';
    const res = await this.request<{ positions: PositionRecord[]; count: number }>(
      `/api/v1/positions${qs}`
    );
    return res.positions ?? [];
  }

  closePosition(
    positionId: string,
    exitPrice?: number
  ): Promise<{ position_id: string; exit_price: number; result: unknown }> {
    return this.request(`/api/v1/positions/${encodeURIComponent(positionId)}/close`, {
      method: 'POST',
      body: JSON.stringify(exitPrice !== undefined ? { exit_price: exitPrice } : {}),
    });
  }

  async getOrders(): Promise<OrderRecord[]> {
    const res = await this.request<{ orders: OrderRecord[]; count: number }>('/api/v1/orders');
    return res.orders ?? [];
  }

  submitManualOrder(
    payload: ManualOrderPayload
  ): Promise<{ order: OrderRecord; risk_decision?: RiskDecision }> {
    return this.request('/api/v1/orders', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async cancelOrder(orderId: string): Promise<OrderRecord> {
    const res = await this.request<{ order: OrderRecord } | OrderRecord>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/cancel`,
      {
        method: 'POST',
        body: JSON.stringify({}),
      }
    );
    return 'order' in res ? res.order : res;
  }

  async reconcileOrder(
    orderId: string,
    rationale = 'Operator manual reconciliation from Command Center',
    manualTargetStatus?: OrderStatus
  ): Promise<OrderRecord> {
    const res = await this.request<{ order: OrderRecord }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/reconcile`,
      {
        method: 'POST',
        body: JSON.stringify({
          rationale,
          ...(manualTargetStatus ? { manual_target_status: manualTargetStatus } : {}),
        }),
      }
    );
    return res.order;
  }

  // Risk & Kill Switch
  async getRiskStatus(): Promise<RiskStatusSnapshot> {
    const [limitsRes, expRes, ddRes] = await Promise.all([
      this.request<RiskLimitsResponse>('/api/v1/risk/limits'),
      this.request<RiskExposureResponse>('/api/v1/risk/exposure'),
      this.request<RiskDrawdownResponse>('/api/v1/risk/drawdown'),
    ]);
    return {
      config: limitsRes.config,
      kill_switch: limitsRes.kill_switch,
      operating_mode: limitsRes.operating_mode,
      exposure: expRes.exposure,
      drawdown: ddRes,
      open_positions_count: expRes.open_positions_count,
    };
  }

  async getRiskDecisions(limit = 50): Promise<RiskDecision[]> {
    const res = await this.request<{ decisions: RiskDecision[]; count: number }>(
      `/api/v1/risk/decisions?limit=${limit}`
    );
    return res.decisions ?? [];
  }

  async setKillSwitch(
    active: boolean,
    reason: string,
    requireFlat = false
  ): Promise<{ kill_switch: KillSwitchState; operating_mode: OperatingMode }> {
    return this.request('/api/v1/risk/kill-switch/toggle', {
      method: 'POST',
      body: JSON.stringify({ active, reason, require_flat: requireFlat }),
    });
  }

  // Portfolio & Analytics
  async getPortfolioSummary(): Promise<PortfolioSummary> {
    const [portRes, ddRes] = await Promise.all([
      this.request<{
        account: PortfolioSummary['account'];
        open_positions_count: number;
        exposure: PortfolioSummary['exposure'];
      }>('/api/v1/portfolio'),
      this.request<RiskDrawdownResponse>('/api/v1/risk/drawdown'),
    ]);
    return {
      account: portRes.account,
      open_positions_count: portRes.open_positions_count,
      exposure: portRes.exposure,
      drawdown: ddRes,
    };
  }

  async getEquityCurve(limit = 200): Promise<EquityPoint[]> {
    const res = await this.request<{ account_id: string; points: EquityPoint[]; count: number }>(
      `/api/v1/portfolio/equity-curve?limit=${limit}`
    );
    return res.points ?? [];
  }

  // Economic Calendar
  async getCalendarEvents(currency?: string): Promise<{
    events: EconomicCalendarEvent[];
    blackouts: CalendarBlackoutWindow[];
  }> {
    const qs = currency ? `?${new URLSearchParams({ currency }).toString()}` : '';
    const [evRes, blRes] = await Promise.all([
      this.request<{ events: EconomicCalendarEvent[]; count: number }>(
        `/api/v1/calendar/events${qs}`
      ),
      this.request<{ blackouts: CalendarBlackoutWindow[]; count: number }>(
        `/api/v1/calendar/blackouts${qs}`
      ),
    ]);
    return {
      events: evRes.events ?? [],
      blackouts: blRes.blackouts ?? [],
    };
  }

  // Trade Journal
  async getJournalEntries(): Promise<JournalEntry[]> {
    const res = await this.request<{ entries: JournalEntry[]; count: number }>('/api/v1/journal');
    return res.entries ?? [];
  }

  createJournalEntry(entry: {
    symbol: string;
    category: string;
    title: string;
    body: string;
    tags: string[];
    position_id?: string | null;
    realized_pnl_acct?: number | null;
  }): Promise<JournalEntry> {
    return this.request('/api/v1/journal', {
      method: 'POST',
      body: JSON.stringify(entry),
    });
  }

  updateJournalEntry(
    entryId: string,
    patch: Partial<{
      title: string;
      body: string;
      category: string;
      tags: string[];
      realized_pnl_acct: number | null;
    }>
  ): Promise<JournalEntry> {
    return this.request(`/api/v1/journal/${encodeURIComponent(entryId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    });
  }

  deleteJournalEntry(entryId: string): Promise<{ deleted: boolean; entry_id: string }> {
    return this.request(`/api/v1/journal/${encodeURIComponent(entryId)}`, {
      method: 'DELETE',
    });
  }

  async exportJournal(format: 'csv' | 'json'): Promise<Blob> {
    const url = `${getApiBaseUrl()}/api/v1/journal/export?format=${format}`;
    const headers = new Headers();
    const token = this.getToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }
    const res = await fetch(url, { headers, credentials: 'include' });
    if (!res.ok) {
      throw new ApiError(`Export failed (${res.status})`, res.status);
    }
    return res.blob();
  }

  // Settings & Mode Transitions
  getSettings(): Promise<SettingsPayload> {
    return this.request('/api/v1/settings');
  }

  updatePreferences(displayTimezone: string): Promise<{ display_timezone: string }> {
    return this.request('/api/v1/settings/preferences', {
      method: 'PATCH',
      body: JSON.stringify({ display_timezone: displayTimezone }),
    });
  }

  issueModeConfirmToken(): Promise<{ token: string; expires_at_utc: string }> {
    return this.request('/api/v1/settings/mode/confirm-token', {
      method: 'POST',
      body: JSON.stringify({}),
    });
  }

  transitionMode(
    targetMode: OperatingMode,
    reason: string,
    confirmationToken?: string,
    feedState?: DataFeedState
  ): Promise<{ transition: Record<string, unknown>; operating_mode: OperatingMode }> {
    return this.request('/api/v1/settings/mode', {
      method: 'POST',
      body: JSON.stringify({
        target_mode: targetMode,
        reason,
        ...(confirmationToken ? { confirmation_token: confirmationToken } : {}),
        ...(feedState ? { feed_state: feedState } : {}),
      }),
    });
  }
}

export const apiClient = new UltronApiClient();
