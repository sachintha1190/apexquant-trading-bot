import { useEffect, useRef, useState } from 'react';
import { getToken } from '../api';

export function useLiveStream({ enabled, onTradeExecuted, onScanComplete, onPortfolioUpdate }) {
  const [status, setStatus] = useState('disconnected'); // connected | connecting | disconnected
  const [ticks, setTicks] = useState({});
  const [wsClients, setWsClients] = useState(0);
  const [lastTickAt, setLastTickAt] = useState('');
  const callbacksRef = useRef({ onTradeExecuted, onScanComplete, onPortfolioUpdate });

  useEffect(() => {
    callbacksRef.current = { onTradeExecuted, onScanComplete, onPortfolioUpdate };
  }, [onTradeExecuted, onScanComplete, onPortfolioUpdate]);

  useEffect(() => {
    if (!enabled) {
      setStatus('disconnected');
      return undefined;
    }

    let closed = false;
    let ws = null;
    let retryTimer = null;
    let pingTimer = null;
    let attempt = 0;

    const connect = () => {
      if (closed) return;
      const token = getToken();
      if (!token) return;
      setStatus('connecting');

      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${proto}//${window.location.host}/ws/live?token=${encodeURIComponent(token)}`;
      ws = new WebSocket(url);

      ws.onopen = () => {
        attempt = 0;
        setStatus('connected');
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping' }));
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.ws_clients !== undefined) setWsClients(msg.ws_clients);
          if (msg.type === 'connected' && msg.ticks) {
            setTicks((prev) => ({ ...prev, ...msg.ticks }));
          } else if (msg.type === 'price_ticks' && msg.ticks) {
            setTicks((prev) => ({ ...prev, ...msg.ticks }));
            const first = Object.values(msg.ticks)[0];
            if (first?.timestamp) setLastTickAt(first.timestamp);
          } else if (msg.type === 'trade_executed') {
            callbacksRef.current.onTradeExecuted?.(msg);
          } else if (msg.type === 'scan_complete') {
            callbacksRef.current.onScanComplete?.(msg);
          } else if (msg.type === 'portfolio_update') {
            callbacksRef.current.onPortfolioUpdate?.(msg);
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        if (pingTimer) clearInterval(pingTimer);
        if (closed) return;
        setStatus('disconnected');
        attempt = Math.min(attempt + 1, 5);
        retryTimer = setTimeout(connect, 1000 * attempt);
      };

      ws.onerror = () => {
        try { ws.close(); } catch { /* noop */ }
      };
    };

    connect();
    return () => {
      closed = true;
      if (pingTimer) clearInterval(pingTimer);
      if (retryTimer) clearTimeout(retryTimer);
      if (ws) {
        try { ws.close(); } catch { /* noop */ }
      }
    };
  }, [enabled]);

  return { status, ticks, wsClients, lastTickAt };
}
