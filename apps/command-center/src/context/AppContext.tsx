import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { apiClient, isLocalDesktop } from '../api/client';
import { UltronWsSubscriber } from '../api/ws';
import type {
  AuthUser,
  DataFeedState,
  OperatingMode,
  SystemHealthResponse,
  Timeframe,
} from '../types/ultron';
import type { DisplayTimezone } from '../utils/timezone';

interface AppContextValue {
  timezone: DisplayTimezone;
  setTimezone: (tz: DisplayTimezone) => void;
  selectedSymbol: string;
  setSelectedSymbol: (sym: string) => void;
  selectedTimeframe: Timeframe;
  setSelectedTimeframe: (tf: Timeframe) => void;
  health: SystemHealthResponse | null;
  healthError: string | null;
  operatingMode: OperatingMode;
  feedState: DataFeedState;
  killSwitchActive: boolean;
  setKillSwitchActive: (active: boolean) => void;
  user: AuthUser | null;
  localDesktop: boolean;
  setUser: (user: AuthUser | null, token?: string | null) => void;
  authModalOpen: boolean;
  setAuthModalOpen: (open: boolean) => void;
  wsConnected: boolean;
  refreshHealth: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | undefined>(undefined);

const TOKEN_STORAGE_KEY = 'ultron_cc_token';
const TZ_STORAGE_KEY = 'ultron_cc_timezone';

function deriveFeedState(health: SystemHealthResponse | null): DataFeedState {
  if (!health) return 'OFFLINE';
  if (health.operating_mode === 'HISTORICAL_REPLAY') return 'REPLAY';
  if (health.operating_mode === 'PAPER' || health.operating_mode === 'SHADOW') return 'PAPER';
  if (!health.broker?.connected) return 'OFFLINE';
  if (health.operating_mode === 'LIVE_AUTOMATIC') return 'LIVE';
  return 'PAPER';
}

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [timezone, setTimezoneState] = useState<DisplayTimezone>(() => {
    const saved = window.sessionStorage?.getItem(TZ_STORAGE_KEY);
    if (saved === 'UTC' || saved === 'Asia/Kolkata' || saved === 'local') return saved;
    return 'UTC';
  });
  const [selectedSymbol, setSelectedSymbol] = useState<string>('XAUUSD');
  const [selectedTimeframe, setSelectedTimeframe] = useState<Timeframe>('1h');
  const [health, setHealth] = useState<SystemHealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [killSwitchActive, setKillSwitchActive] = useState<boolean>(false);
  const localDesktop = isLocalDesktop();
  const [user, setUserState] = useState<AuthUser | null>(() =>
    localDesktop ? { user_id: 'usr-admin', username: 'local-desktop', role: 'ADMIN' } : null
  );
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);
  const [wsConnected, setWsConnected] = useState<boolean>(false);

  const setTimezone = useCallback((tz: DisplayTimezone) => {
    setTimezoneState(tz);
    try {
      window.sessionStorage?.setItem(TZ_STORAGE_KEY, tz);
    } catch {
      // ignore storage failure
    }
  }, []);

  const setUser = useCallback((nextUser: AuthUser | null, token?: string | null) => {
    setUserState(nextUser);
    if (token !== undefined) {
      apiClient.setToken(token);
      try {
        if (token) {
          window.sessionStorage?.setItem(TOKEN_STORAGE_KEY, token);
        } else {
          window.sessionStorage?.removeItem(TOKEN_STORAGE_KEY);
        }
      } catch {
        // ignore storage failure
      }
    }
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const data = await apiClient.getHealth();
      setHealth(data);
      setKillSwitchActive(Boolean(data.kill_switch_active));
      setHealthError(null);
    } catch (err) {
      setHealthError(err instanceof Error ? err.message : 'API offline');
    }
  }, []);

  useEffect(() => {
    apiClient.setUnauthorizedHandler(() => {
      setUserState(null);
      apiClient.setToken(null);
      try {
        window.sessionStorage?.removeItem(TOKEN_STORAGE_KEY);
      } catch {
        // ignore
      }
    });
    return () => apiClient.setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    try {
      const existingToken = window.sessionStorage?.getItem(TOKEN_STORAGE_KEY);
      apiClient.setToken(localDesktop ? null : existingToken);
      apiClient
        .getMe()
        .then((u) => setUserState(u))
        .catch(() => {
          if (existingToken) {
            apiClient.setToken(null);
            window.sessionStorage?.removeItem(TOKEN_STORAGE_KEY);
          }
        });
    } catch {
      // ignore
    }

    void refreshHealth();
  }, [refreshHealth, localDesktop]);

  useEffect(() => {
    const token = apiClient.getToken();
    if (!token && !user) {
      setWsConnected(false);
      return;
    }

    const sub = new UltronWsSubscriber();
    const unsub = sub.subscribe(
      'system',
      (env) => {
        if (env.type === 'kill_switch.triggered') {
          setKillSwitchActive(true);
          void refreshHealth();
        } else if (env.type === 'kill_switch.reset') {
          setKillSwitchActive(false);
          void refreshHealth();
        } else if (env.type === 'mode.transitioned') {
          void refreshHealth();
        }
      },
      (connected) => setWsConnected(connected),
      () => apiClient.getToken()
    );
    return unsub;
  }, [user, refreshHealth]);

  const operatingMode: OperatingMode = health?.operating_mode ?? 'PAPER';
  const feedState: DataFeedState = deriveFeedState(health);

  return (
    <AppContext.Provider
      value={{
        timezone,
        setTimezone,
        selectedSymbol,
        setSelectedSymbol,
        selectedTimeframe,
        setSelectedTimeframe,
        health,
        healthError,
        operatingMode,
        feedState,
        killSwitchActive,
        setKillSwitchActive,
        user,
        localDesktop,
        setUser,
        authModalOpen,
        setAuthModalOpen,
        wsConnected,
        refreshHealth,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export function useAppContext(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error('useAppContext must be used inside AppProvider');
  }
  return ctx;
}

