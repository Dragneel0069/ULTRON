import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { labApi } from '../api/labClient';
import type { AuthUser, Timeframe } from '../types/lab';
import type { DisplayTimezone } from '../utils/timezone';

interface LabContextValue {
  timezone: DisplayTimezone;
  setTimezone: (tz: DisplayTimezone) => void;
  selectedSymbol: string;
  setSelectedSymbol: (sym: string) => void;
  selectedTimeframe: Timeframe;
  setSelectedTimeframe: (tf: Timeframe) => void;
  user: AuthUser | null;
  setUser: (user: AuthUser | null, token?: string | null) => void;
  authModalOpen: boolean;
  setAuthModalOpen: (open: boolean) => void;
}

const LabContext = createContext<LabContextValue | undefined>(undefined);

const LAB_TZ_KEY = 'ultron_lab_timezone';
const LAB_TOKEN_KEY = 'ultron_lab_token';

export const LabProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [timezone, setTimezoneState] = useState<DisplayTimezone>(() => {
    const saved = window.sessionStorage?.getItem(LAB_TZ_KEY);
    if (saved === 'UTC' || saved === 'Asia/Kolkata' || saved === 'local') return saved;
    return 'UTC';
  });
  const [selectedSymbol, setSelectedSymbol] = useState<string>('XAUUSD');
  const [selectedTimeframe, setSelectedTimeframe] = useState<Timeframe>('1h');
  const [user, setUserState] = useState<AuthUser | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);

  const setTimezone = useCallback((tz: DisplayTimezone) => {
    setTimezoneState(tz);
    try {
      window.sessionStorage?.setItem(LAB_TZ_KEY, tz);
    } catch {
      // ignore
    }
  }, []);

  const setUser = useCallback((nextUser: AuthUser | null, token?: string | null) => {
    setUserState(nextUser);
    if (token !== undefined) {
      labApi.setToken(token);
      try {
        if (token) window.sessionStorage?.setItem(LAB_TOKEN_KEY, token);
        else window.sessionStorage?.removeItem(LAB_TOKEN_KEY);
      } catch {
        // ignore
      }
    }
  }, []);

  useEffect(() => {
    labApi.setUnauthorizedHandler(() => {
      setUserState(null);
      labApi.setToken(null);
      try {
        window.sessionStorage?.removeItem(LAB_TOKEN_KEY);
      } catch {
        // ignore
      }
    });
    return () => labApi.setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    try {
      const existing = window.sessionStorage?.getItem(LAB_TOKEN_KEY);
      if (existing) {
        labApi.setToken(existing);
        labApi
          .getMe()
          .then((u) => setUserState(u))
          .catch(() => {
            labApi.setToken(null);
            window.sessionStorage?.removeItem(LAB_TOKEN_KEY);
          });
      }
    } catch {
      // ignore
    }
  }, []);

  return (
    <LabContext.Provider
      value={{
        timezone,
        setTimezone,
        selectedSymbol,
        setSelectedSymbol,
        selectedTimeframe,
        setSelectedTimeframe,
        user,
        setUser,
        authModalOpen,
        setAuthModalOpen,
      }}
    >
      {children}
    </LabContext.Provider>
  );
};

export function useLabContext(): LabContextValue {
  const ctx = useContext(LabContext);
  if (!ctx) throw new Error('useLabContext must be used within LabProvider');
  return ctx;
}
