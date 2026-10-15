// Keeps a WebSocket to the sync server open (with reconnect) and exposes send().
import { useCallback, useEffect, useRef, useState } from 'react';

import type { Session } from './api';

export type ServerMessage = {
  type: 'ack' | 'result' | 'event' | 'presence' | 'error' | 'pong' | 'sync' | 'command';
  id?: string;
  from?: string;
  text?: string;
  subtype?: string;
  question?: string;
  delivered?: boolean;
  queued?: boolean;
  device?: string;
  online?: boolean;
  error?: string;
  action?: string;
  params?: Record<string, unknown>;
};

export function useNovaSocket(session: Session | null, onMessage: (m: ServerMessage) => void) {
  const [connected, setConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const handler = useRef(onMessage);
  useEffect(() => {
    handler.current = onMessage;
  }, [onMessage]);

  useEffect(() => {
    if (!session) return;
    let closed = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;
    let delay = 1000;

    const open = () => {
      const base = session.server.replace(/^http/, 'ws');
      const ws = new WebSocket(
        `${base}/ws?token=${encodeURIComponent(session.token)}&device_id=${encodeURIComponent(session.deviceId)}`,
      );
      wsRef.current = ws;
      ws.onopen = () => {
        delay = 1000;
        setConnected(true);
        ping = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send('{"type":"ping"}'), 25000);
      };
      ws.onmessage = (e) => {
        try {
          handler.current(JSON.parse(String(e.data)));
        } catch {
          // ignore malformed frames
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (ping) clearInterval(ping);
        if (!closed) {
          retry = setTimeout(open, delay);
          delay = Math.min(delay * 2, 30000);
        }
      };
      ws.onerror = () => ws.close();
    };
    open();

    return () => {
      closed = true;
      if (retry) clearTimeout(retry);
      if (ping) clearInterval(ping);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [session]);

  const send = useCallback((payload: object): boolean => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify(payload));
    return true;
  }, []);

  return { connected, send };
}
