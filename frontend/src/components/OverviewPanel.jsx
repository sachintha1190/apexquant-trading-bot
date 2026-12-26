import { useMemo, useState } from 'react';
import { actionClass, fmtMoney, fmtPrice, fmtSigned, signClass } from '../api';
import { CandlestickChart } from './Charts';

export function OverviewPanel({
  portfolio,
  signals,
  macro,
  ticks,
  previewAnalysis,
  onSelectSymbol,
  onClosePosition,
  onAddTicker,
  onRemoveTicker,
}) {
  const [filter, setFilter] = useState('all');
  const [newTicker, setNewTicker] = useState('');

  // Recompute live mark-to-market positions & P&L using WebSocket ticks
  const livePortfolio = useMemo(() => {
    if (!portfolio) return null;
    let invested = 0;
    let unrealized = 0;
    const positions = (portfolio.positions || []).map((p) => {
      const livePx = ticks[p.symbol]?.price ?? p.current_price;
      const mv = p.quantity * livePx;
      const upnl = (livePx - p.entry_price) * p.quantity;
      const upnlPct = p.entry_price > 0 ? ((livePx / p.entry_price) - 1) * 100 : 0;
      invested += mv;
      unrealized += upnl;
      return { ...p, live_price: livePx, market_value: mv, unrealized_pnl: upnl, unrealized_pnl_pct: upnlPct, dir: ticks[p.symbol]?.direction };
    });
    const equity = (portfolio.cash || 0) + invested;
    const totalPnl = equity - (portfolio.initial_capital || 100000);
    const totalPnlPct = (totalPnl / (portfolio.initial_capital || 100000)) * 100;
    return { ...portfolio, positions, invested, unrealized_pnl: unrealized, equity, total_pnl: totalPnl, total_pnl_pct: totalPnlPct };
  }, [portfolio, ticks]);

  const filteredSignals = useMemo(() => {
    if (filter === 'all') return signals;
    return signals.filter((s) => s.asset_class === filter);
  }, [signals, filter]);

  const submitTicker = async (e) => {
    e.preventDefault();
    const sym = newTicker.trim().toUpperCase();
    if (!sym) return;
    await onAddTicker(sym);
    setNewTicker('');
  };

  return (
    <div>
      {/* KPI P&L Strip */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Live Equity</span>
          <span className="kpi-value mono">{fmtMoney(livePortfolio?.equity)}</span>
          <span className="kpi-sub mono">Cash: {fmtMoney(livePortfolio?.cash)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Total P&amp;L</span>
          <span className={`kpi-value mono ${signClass(livePortfolio?.total_pnl)}`}>
            {(livePortfolio?.total_pnl >= 0 ? '+' : '') + fmtMoney(livePortfolio?.total_pnl)}
          </span>
          <span className={`kpi-sub mono ${signClass(livePortfolio?.total_pnl_pct)}`}>
            {fmtSigned(livePortfolio?.total_pnl_pct, '%')}
          </span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Unrealized P&amp;L</span>
          <span className={`kpi-value mono ${signClass(livePortfolio?.unrealized_pnl)}`}>
            {(livePortfolio?.unrealized_pnl >= 0 ? '+' : '') + fmtMoney(livePortfolio?.unrealized_pnl)}
          </span>
          <span className="kpi-sub mono">Realized: {fmtMoney(livePortfolio?.realized_pnl)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Open Trades</span>
          <span className="kpi-value mono">{livePortfolio?.positions?.length || 0}</span>
          <span className="kpi-sub mono">Invested: {fmtMoney(livePortfolio?.invested)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Win Rate / Macro</span>
          <span className="kpi-value mono">{(livePortfolio?.win_rate_pct || 0).toFixed(1)}%</span>
          <span className={`kpi-sub ${macro?.score >= 15 ? 'bull' : (macro?.score <= -15 ? 'bear' : 'neutral')}`}>
            {macro?.regime || 'Neutral'} ({fmtSigned(macro?.score)})
          </span>
        </div>
      </div>

      {/* Side-by-Side Live Chart + Open Trades Snapshot */}
      <div className="two-col">
        <div className="panel">
          <div className="panel-header">
            <div className="inline-row">
              <h2>Live Chart — {previewAnalysis?.symbol || 'AAPL'}</h2>
              {previewAnalysis?.symbol && (
                <span className="mono" style={{ fontSize: 13 }}>
                  {fmtMoney(ticks[previewAnalysis.symbol]?.price ?? previewAnalysis.technical?.indicators?.price)}
                </span>
              )}
            </div>
            <button
              className="btn btn-secondary btn-sm"
              onClick={() => onSelectSymbol(previewAnalysis?.symbol || 'AAPL')}
            >
              Full Analysis
            </button>
          </div>
          <div className="panel-body">
            <div className="canvas-box canvas-preview">
              {previewAnalysis?.technical?.series ? (
                <CandlestickChart
                  series={previewAnalysis.technical.series}
                  levels={previewAnalysis.technical.levels}
                  overlays={{ sma20: true, sma50: true, levels: true }}
                  livePrice={ticks[previewAnalysis.symbol]?.price}
                />
              ) : (
                <div className="empty-cell">Loading live chart…</div>
              )}
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-header">
            <h2>Open Trades (Live P&amp;L)</h2>
            <span className="muted mono">{livePortfolio?.positions?.length || 0} active</span>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th className="num">Qty</th>
                  <th className="num">Live Px</th>
                  <th className="num">P&amp;L</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {livePortfolio?.positions?.length ? (
                  livePortfolio.positions.map((pos) => (
                    <tr key={pos.symbol}>
                      <td>
                        <div className="sym-stack">
                          <strong>{pos.symbol}</strong>
                          <span>Entry {fmtPrice(pos.entry_price)}</span>
                        </div>
                      </td>
                      <td className="num">{pos.quantity}</td>
                      <td className={`num ${pos.dir === 'up' ? 'tick-up' : (pos.dir === 'down' ? 'tick-down' : '')}`}>
                        {fmtPrice(pos.live_price)}
                      </td>
                      <td className={`num ${signClass(pos.unrealized_pnl)}`}>
                        <div>{fmtMoney(pos.unrealized_pnl)}</div>
                        <small>{fmtSigned(pos.unrealized_pnl_pct, '%')}</small>
                      </td>
                      <td>
                        <button className="btn btn-bear btn-sm" onClick={() => onClosePosition(pos.symbol)}>
                          Close
                        </button>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="5" className="empty-cell">
                      No open positions yet. Pick an asset below to open a paper trade.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Multi-Asset Signal Scanner */}
      <div className="panel">
        <div className="panel-header">
          <div className="inline-row">
            <h2>Multi-Asset Signal Scanner</h2>
            <div className="filter-pills">
              {['all', 'equity', 'etf', 'crypto', 'forex', 'commodity'].map((c) => (
                <button
                  key={c}
                  className={`filter-pill ${filter === c ? 'active' : ''}`}
                  onClick={() => setFilter(c)}
                >
                  {c === 'all' ? 'All' : c.charAt(0).toUpperCase() + c.slice(1)}
                </button>
              ))}
            </div>
          </div>
          <form className="inline-row" onSubmit={submitTicker}>
            <input
              className="input input-sm mono"
              placeholder="Add symbol (AMD, DOGE-USD)"
              value={newTicker}
              onChange={(e) => setNewTicker(e.target.value)}
            />
            <button type="submit" className="btn btn-primary btn-sm">Add</button>
          </form>
        </div>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Class</th>
                <th className="num">Live Price</th>
                <th className="num">1D %</th>
                <th className="num">TA</th>
                <th className="num">FA</th>
                <th className="num">Composite</th>
                <th>Signal</th>
                <th className="num">RSI(14)</th>
                <th className="num">Stop-Loss</th>
                <th className="num">TP1</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredSignals.length ? (
                filteredSignals.map((r) => {
                  const tick = ticks[r.symbol];
                  const livePx = tick?.price ?? r.price;
                  const chg = tick?.change_1d_pct ?? r.change_1d_pct;
                  const flash = tick?.direction === 'up' ? 'tick-up' : (tick?.direction === 'down' ? 'tick-down' : '');
                  return (
                    <tr key={r.symbol}>
                      <td>
                        <div className="sym-stack">
                          <strong>{r.symbol}</strong>
                          <span>{r.name}</span>
                        </div>
                      </td>
                      <td><span className="tag">{r.asset_class}</span></td>
                      <td className={`num ${flash}`}>{fmtPrice(livePx)}</td>
                      <td className={`num ${signClass(chg)}`}>{fmtSigned(chg, '%')}</td>
                      <td className={`num ${signClass(r.ta_score)}`}>{fmtSigned(r.ta_score)}</td>
                      <td className={`num ${signClass(r.fa_score)}`}>{fmtSigned(r.fa_score)}</td>
                      <td className={`num ${signClass(r.composite_score)}`}><strong>{fmtSigned(r.composite_score)}</strong></td>
                      <td><span className={`action-badge ${actionClass(r.action)}`}>{r.action}</span></td>
                      <td className="num">{r.rsi14 ?? '—'}</td>
                      <td className="num bear">{fmtPrice(r.trade_plan?.stop_loss)}</td>
                      <td className="num bull">{fmtPrice(r.trade_plan?.take_profit_1)}</td>
                      <td>
                        <div className="inline-row" style={{ flexWrap: 'nowrap' }}>
                          <button className="btn btn-secondary btn-sm" onClick={() => onSelectSymbol(r.symbol)}>
                            Analyze
                          </button>
                          <button className="btn btn-ghost btn-sm" onClick={() => onRemoveTicker(r.symbol)} title="Remove">
                            ×
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              ) : (
                <tr><td colSpan="12" className="empty-cell">Scanning market assets…</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
