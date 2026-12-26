import { useCallback, useEffect, useState } from 'react';
import { apiRequest, fmtPrice, fmtSigned, getToken, setToken, signClass } from './api';
import { AnalysisPanel } from './components/AnalysisPanel';
import { AuthScreen } from './components/AuthScreen';
import { BacktestPanel } from './components/BacktestPanel';
import { OverviewPanel } from './components/OverviewPanel';
import { SettingsPanel } from './components/SettingsPanel';
import { TradesPanel } from './components/TradesPanel';
import { useLiveStream } from './hooks/useLiveStream';

export default function App() {
  const [user, setUser] = useState(null);
  const [checkingAuth, setCheckingAuth] = useState(Boolean(getToken()));
  const [tab, setTab] = useState('overview');
  const [overview, setOverview] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [activeSymbol, setActiveSymbol] = useState('AAPL');
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);
  const [toastMsg, setToastMsg] = useState(null);

  const notify = useCallback((text, type = 'ok') => {
    setToastMsg({ text, type });
    setTimeout(() => setToastMsg((curr) => (curr?.text === text ? null : curr)), 3200);
  }, []);

  const loadOverview = useCallback(async () => {
    try {
      const data = await apiRequest('/api/overview');
      setOverview(data);
    } catch (err) {
      if (err.status === 401) {
        setToken('');
        setUser(null);
      }
    }
  }, []);

  const loadAnalysis = useCallback(async (symbol, period = '1y', interval = '1d') => {
    const sym = symbol.toUpperCase();
    setActiveSymbol(sym);
    setLoadingAnalysis(true);
    try {
      const data = await apiRequest(`/api/analyze/${encodeURIComponent(sym)}?period=${period}&interval=${interval}`);
      setAnalysis(data);
    } catch (err) {
      notify(err.message, 'err');
    } finally {
      setLoadingAnalysis(false);
    }
  }, [notify]);

  // Verify stored JWT on boot
  useEffect(() => {
    if (!getToken()) {
      setCheckingAuth(false);
      return;
    }
    apiRequest('/api/auth/me')
      .then((res) => setUser(res.user))
      .catch(() => setToken(''))
      .finally(() => setCheckingAuth(false));
  }, []);

  // Load initial data once per authenticated user session
  const userId = user?.id;
  useEffect(() => {
    if (!userId) return undefined;
    loadOverview();
    loadAnalysis('AAPL');
    const timer = setInterval(loadOverview, 20000);
    return () => clearInterval(timer);
  }, [userId, loadOverview, loadAnalysis]);

  // Real-time WebSocket stream
  const { status: wsStatus, ticks, lastTickAt } = useLiveStream({
    enabled: Boolean(user),
    onTradeExecuted: (msg) => {
      if (msg.portfolio) {
        setOverview((prev) => (prev ? { ...prev, portfolio: msg.portfolio } : prev));
      } else {
        loadOverview();
      }
      if (msg.trade) {
        notify(`${msg.trade.side} ${msg.trade.quantity} ${msg.trade.symbol} @ $${msg.trade.fill_price}`, 'ok');
      }
    },
    onScanComplete: () => loadOverview(),
    onPortfolioUpdate: (msg) => {
      if (msg.portfolio) {
        setOverview((prev) => (prev ? { ...prev, portfolio: msg.portfolio } : prev));
      }
    },
  });

  const handleLogout = () => {
    setToken('');
    setUser(null);
    setOverview(null);
    setAnalysis(null);
  };

  const handleSelectSymbol = (sym) => {
    setTab('analysis');
    loadAnalysis(sym);
  };

  const handlePlaceOrder = async (body) => {
    try {
      const res = await apiRequest('/api/orders', { method: 'POST', body: JSON.stringify(body) });
      setOverview((prev) => (prev ? { ...prev, portfolio: res.portfolio } : prev));
      notify(`Executed ${res.execution.side} ${res.execution.quantity} ${res.execution.symbol}`, 'ok');
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleClosePosition = async (sym) => {
    try {
      const res = await apiRequest(`/api/positions/${encodeURIComponent(sym)}/close`, { method: 'POST' });
      setOverview((prev) => (prev ? { ...prev, portfolio: res.portfolio } : prev));
      notify(`Closed ${sym} | P&L $${res.execution.pnl}`, 'ok');
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleUpdateStops = async (sym, payload) => {
    try {
      await apiRequest(`/api/positions/${encodeURIComponent(sym)}`, { method: 'PATCH', body: JSON.stringify(payload) });
      notify(`Updated stops for ${sym}`, 'ok');
      loadOverview();
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleAddTicker = async (sym) => {
    try {
      await apiRequest('/api/watchlist', { method: 'POST', body: JSON.stringify({ symbol: sym }) });
      notify(`Added ${sym} to watchlist`, 'ok');
      setTimeout(loadOverview, 1500);
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleRemoveTicker = async (sym) => {
    try {
      await apiRequest(`/api/watchlist/${encodeURIComponent(sym)}`, { method: 'DELETE' });
      notify(`Removed ${sym}`, 'ok');
      loadOverview();
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleToggleAutoTrade = async (checked) => {
    try {
      await apiRequest('/api/settings', { method: 'PATCH', body: JSON.stringify({ settings: { auto_trade_enabled: checked } }) });
      notify(checked ? 'Auto-Trade Enabled (Paper Mode)' : 'Auto-Trade Disabled', 'ok');
      loadOverview();
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleScanNow = async () => {
    try {
      await apiRequest('/api/bot/scan', { method: 'POST' });
      notify('Live market scan triggered', 'ok');
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  const handleResetAccount = async () => {
    if (!window.confirm('Reset your paper trading account to $100,000 and clear all positions/trades?')) return;
    try {
      const res = await apiRequest('/api/account/reset', { method: 'POST', body: JSON.stringify({ initial_capital: 100000 }) });
      setOverview((prev) => (prev ? { ...prev, portfolio: res.portfolio } : prev));
      notify('Paper account reset to $100,000', 'ok');
    } catch (err) {
      notify(err.message, 'err');
    }
  };

  if (checkingAuth) {
    return <div className="auth-page"><div className="muted">Checking session…</div></div>;
  }

  if (!user) {
    return <AuthScreen onAuthenticated={(u) => setUser(u)} />;
  }

  const wsClass = wsStatus === 'connected' ? 'live' : (wsStatus === 'connecting' ? 'connecting' : 'offline');
  const tickerList = (overview?.signals || []).slice(0, 12);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">AQ</div>
          <div>
            <h1 className="brand-title">ApexQuant</h1>
            <div className="brand-sub">FastAPI · SQLAlchemy · WebSocket · React</div>
          </div>
        </div>

        <nav className="nav-tabs" aria-label="Dashboard sections">
          {[
            ['overview', 'Overview'],
            ['analysis', 'Charts & TA/FA'],
            ['trades', 'Open Trades & P&L'],
            ['backtest', 'Backtest'],
            ['settings', 'Settings'],
          ].map(([id, label]) => (
            <button
              key={id}
              className={`nav-tab ${tab === id ? 'active' : ''}`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </nav>

        <div className="topbar-controls">
          <div className={`status-chip ${wsClass}`} title="WebSocket live price feed">
            <span className="dot" />
            <span>{wsStatus === 'connected' ? `WS Live ${lastTickAt || ''}` : wsStatus}</span>
          </div>
          <label className="toggle-wrap">
            <input
              type="checkbox"
              checked={Boolean(overview?.status?.auto_trade_enabled)}
              onChange={(e) => handleToggleAutoTrade(e.target.checked)}
            />
            <span className="toggle-track"><span className="toggle-thumb" /></span>
            <span>Auto</span>
          </label>
          <button className="btn btn-secondary btn-sm" onClick={handleScanNow}>Scan</button>
          <div className="user-pill">
            <span>{user.username}</span>
            <button className="btn btn-ghost btn-sm" style={{ padding: '2px 7px' }} onClick={handleLogout}>
              Sign out
            </button>
          </div>
        </div>
      </header>

      {/* Live WebSocket Price Ticker Tape */}
      <div className="ticker-tape" aria-label="Live price stream">
        {tickerList.map((s) => {
          const tick = ticks[s.symbol];
          const px = tick?.price ?? s.price;
          const chg = tick?.change_1d_pct ?? s.change_1d_pct;
          return (
            <div
              key={s.symbol}
              className={`ticker-item ${tick?.direction === 'up' ? 'tick-up' : (tick?.direction === 'down' ? 'tick-down' : '')}`}
              onClick={() => handleSelectSymbol(s.symbol)}
            >
              <span className="ticker-sym">{s.symbol}</span>
              <span className="ticker-px">{fmtPrice(px)}</span>
              <span className={`ticker-chg ${signClass(chg)}`}>{fmtSigned(chg, '%')}</span>
            </div>
          );
        })}
      </div>

      <main className="main-content">
        {tab === 'overview' && (
          <OverviewPanel
            portfolio={overview?.portfolio}
            signals={overview?.signals || []}
            macro={overview?.macro}
            ticks={ticks}
            previewAnalysis={analysis}
            onSelectSymbol={handleSelectSymbol}
            onClosePosition={handleClosePosition}
            onAddTicker={handleAddTicker}
            onRemoveTicker={handleRemoveTicker}
          />
        )}
        {tab === 'analysis' && (
          <AnalysisPanel
            analysis={analysis}
            symbol={activeSymbol}
            loading={loadingAnalysis}
            ticks={ticks}
            onAnalyze={loadAnalysis}
            onPlaceOrder={handlePlaceOrder}
            onClosePosition={handleClosePosition}
          />
        )}
        {tab === 'trades' && (
          <TradesPanel
            portfolio={overview?.portfolio}
            logs={overview?.logs || []}
            ticks={ticks}
            onClosePosition={handleClosePosition}
            onUpdateStops={handleUpdateStops}
            onResetAccount={handleResetAccount}
          />
        )}
        {tab === 'backtest' && <BacktestPanel onNotify={notify} />}
        {tab === 'settings' && (
          <SettingsPanel
            user={user}
            settings={overview?.status?.settings}
            onUserUpdated={setUser}
            onSettingsSaved={(s) => setOverview((prev) => (prev ? { ...prev, status: { ...prev.status, settings: s } } : prev))}
            onNotify={notify}
          />
        )}
      </main>

      <footer className="app-footer">
        <span>ApexQuant v2.0 — Multi-user paper trading simulator (SQLAlchemy + JWT + WebSockets + React). Educational use only.</span>
        <span className="mono">Scans: {overview?.status?.scan_count || 0}</span>
      </footer>

      {toastMsg && <div className={`toast ${toastMsg.type}`}>{toastMsg.text}</div>}
    </div>
  );
}
