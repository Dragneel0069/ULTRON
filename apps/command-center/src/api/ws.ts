import type { WsEnvelope } from '../types/ultron';

export type WsChannel = 'market' | 'signals' | 'orders' | 'system';

export function resolveWsUrl(channel: WsChannel, token?: string | null): string {
  const configured = import.meta.env.VITE_WS_BASE_URL;
  const base = configured
    ? `${configured.replace(/\/+$/, '')}/ws/${channel}`
    : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws/${channel}`;
  if (token) {
    const sep = base.includes('?') ? '&' : '?';
    return `${base}${sep}token=${encodeURIComponent(token)}`;
  }
  return base;
}

export class UltronWsSubscriber {
  private sockets = new Map<WsChannel, WebSocket>();
  private timers = new Map<WsChannel, number>();
  private closed = false;

  subscribe(
    channel: WsChannel,
    onMessage: (envelope: WsEnvelope) => void,
    onStatus?: (connected: boolean) => void,
    getToken?: () => string | null
  ): () => void {
    this.closed = false;
    let attempt = 0;

    const connect = () => {
      if (this.closed || typeof WebSocket === 'undefined') return;
      try {
        const token = getToken?.() ?? null;
        const ws = new WebSocket(resolveWsUrl(channel, token));
        this.sockets.set(channel, ws);

        ws.onopen = () => {
          attempt = 0;
          onStatus?.(true);
        };

        ws.onmessage = (event) => {
          try {
            const parsed = JSON.parse(String(event.data)) as WsEnvelope;
            onMessage(parsed);
          } catch {
            // Ignore malformed frame safely
          }
        };

        ws.onclose = () => {
          onStatus?.(false);
          if (!this.closed) {
            const delayMs = Math.min(15000, 1000 * 2 ** attempt);
            attempt += 1;
            const timer = window.setTimeout(connect, delayMs);
            this.timers.set(channel, timer);
          }
        };

        ws.onerror = () => {
          onStatus?.(false);
        };
      } catch {
        onStatus?.(false);
      }
    };

    connect();

    return () => {
      this.closed = true;
      const timer = this.timers.get(channel);
      if (timer !== undefined) {
        window.clearTimeout(timer);
        this.timers.delete(channel);
      }
      const ws = this.sockets.get(channel);
      if (ws) {
        ws.close();
        this.sockets.delete(channel);
      }
    };
  }
}
