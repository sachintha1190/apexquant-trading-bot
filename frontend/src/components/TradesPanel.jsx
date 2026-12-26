import { useMemo, useState } from 'react';
import { fmtMoney, fmtPrice, fmtSigned, signClass } from '../api';
import { EquityCurveChart } from './Charts';

export function TradesPanel({ portfolio, logs, ticks, onClosePosition, onUpdateStops, onResetAccount }) {
  const [editing, setEditing] = useState(null); // { symbol, sl, tp }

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
    return { ...portfolio, positions, invested, unrealized_pnl: unrealized, equity, total_pnl: totalPnl };
  }, [portfolio, ticks]);

  const saveStops = async (e) => {
    e.preventDefault();
    if (!editing) return;
    await onUpdateStops(editing.symbol, {
      stop_loss: editing.sl ? Number(editing.sl) : null,
      take_profit: editing.tp ? Number(editing.tp) : null,
    });
    setEditing(null);
  };

  const curve = livePortfolio?.equity_curve || [];
  const curveVals = curve.map((c) => c.equity);
  if (curveVals.length && livePortfolio?.equity) {
    curveVals[curveVals.length - 1] = livePortfolio.equity;
  }

  return (
    <div>
      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Live Equity</span>
          <span className="kpi-value mono">{fmtMoney(livePortfolio?.equity)}</span>
          <span className="kpi-sub mono">Cash: {fmtMoney(livePortfolio?.cash)}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Unrealized P&amp;L</span>
          <span className={`kpi-value mono ${signClass(livePortfolio?.unrealized_pnl)}`}>
            {(livePortfolio?.unrealized_pnl >= 0 ? '+' : '') + fmtMoney(livePortfolio?.unrealized_pnl)}
          </span>
          <span className="kpi-sub mono">{livePortfolio?.positions?.length || 0} open trade(s)</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Realized P&amp;L</span>
          <span className={`kpi-value mono ${signClass(livePortfolio?.realized_pnl)}`}>
            {(livePortfolio?.realized_pnl >= 0 ? '+' : '') + fmtMoney(livePortfolio?.realized_pnl)}
          </span>
          <span className="kpi-sub mono">{livePortfolio?.total_closed_trades || 0} closed trade(s)</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Profit Factor / DD</span>
          <span className="kpi-value mono">{(livePortfolio?.profit_factor || 0).toFixed(2)}</span>
          <span className="kpi-sub mono bear">Max DD: {(livePortfolio?.drawdown_pct || 0).toFixed(2)}%</span>
        </div>
      </div>

      <div className="two-col">
        <div className="panel">
          <div className="panel-header">
            <h2>Account Equity Curve</h2>
            <button className="btn btn-ghost btn-sm" onClick={onResetAccount}>Reset Paper Account</button>
          </div>
          <div className="panel-body">
            <div className="canvas-box canvas-equity">
              <EquityCurveChart primary={curveVals} dates={curve.map((c) => c.timestamp)} />
            </div>
          </div>
        </div>
        <div className="panel">
          <div className="panel-header"><h2>Live Activity Log</h2></div>
          <div className="panel-body">
            <div className="log-feed mono">
              {(logs || []).map((l, i) => (
                <div key={i} className="log-entry">
                  <span className="muted">{String(l.timestamp || '').slice(11)}</span>
                  <span className={`log-lvl ${l.level}`}>{l.level}</span>
                  <span>{l.message}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2>Open Positions (Real-Time WebSocket P&amp;L)</h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Class</th>
                <th className="num">Qty</th>
                <th className="num">Entry</th>
                <th className="num">Live Price</th>
                <th className="num">Value</th>
                <th className="num">Unrealized P&amp;L</th>
                <th className="num">Stop-Loss</th>
                <th className="num">Take-Profit</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {livePortfolio?.positions?.length ? (
                livePortfolio.positions.map((pos) => (
                  <tr key={pos.symbol}>
                    <td><strong className="mono">{pos.symbol}</strong></td>
                    <td><span className="tag">{pos.asset_class}</span></td>
                    <td className="num">{pos.quantity}</td>
                    <td className="num">{fmtPrice(pos.entry_price)}</td>
                    <td className={`num ${pos.dir === 'up' ? 'tick-up' : (pos.dir === 'down' ? 'tick-down' : '')}`}>
                      {fmtPrice(pos.live_price)}
                    </td>
                    <td className="num">{fmtMoney(pos.market_value)}</td>
                    <td className={`num ${signClass(pos.unrealized_pnl)}`}>
                      {fmtMoney(pos.unrealized_pnl)} ({fmtSigned(pos.unrealized_pnl_pct, '%')})
                    </td>
                    <td className="num bear">{pos.stop_loss ? fmtPrice(pos.stop_loss) : '—'}</td>
                    <td className="num bull">{pos.take_profit ? fmtPrice(pos.take_profit) : '—'}</td>
                    <td>
                      <div className="inline-row" style={{ flexWrap: 'nowrap' }}>
                        <button
                          className="btn btn-secondary btn-sm"
                          onClick={() => setEditing({ symbol: pos.symbol, sl: pos.stop_loss || '', tp: pos.take_profit || '' })}
                        >
                          Stops
                        </button>
                        <button className="btn btn-bear btn-sm" onClick={() => onClosePosition(pos.symbol)}>
                          Close
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr><td colSpan="10" className="empty-cell">No open positions</td></tr>
              )}
            </tbody>
          </table>
        </div>

        {editing && (
          <form
            className="panel-body inline-row"
            style={{ borderTop: '1px solid var(--border-subtle)', background: 'var(--bg-canvas)' }}
            onSubmit={saveStops}
          >
            <strong className="mono">Edit {editing.symbol} Stops:</strong>
            <input
              className="input input-sm mono"
              type="number"
              step="any"
              placeholder="Stop-Loss"
              value={editing.sl}
              onChange={(e) => setEditing({ ...editing, sl: e.target.value })}
            />
            <input
              className="input input-sm mono"
              type="number"
              step="any"
              placeholder="Take-Profit"
              value={editing.tp}
              onChange={(e) => setEditing({ ...editing, tp: e.target.value })}
            />
            <button type="submit" className="btn btn-primary btn-sm">Save Stops</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>Cancel</button>
          </form>
        )}
      </div>

      <div className="panel">
        <div className="panel-header"><h2>Trade Execution Journal</h2></div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Time (UTC)</th>
                <th>Symbol</th>
                <th>Side</th>
                <th className="num">Qty</th>
                <th className="num">Fill Price</th>
                <th className="num">Gross Value</th>
                <th className="num">Fee</th>
                <th className="num">Realized P&amp;L</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {livePortfolio?.trades?.length ? (
                livePortfolio.trades.map((t) => (
                  <tr key={t.id || `${t.timestamp}-${t.symbol}`}>
                    <td className="mono muted">{t.timestamp}</td>
                    <td><strong className="mono">{t.symbol}</strong></td>
                    <td><span className={`action-badge ${t.side === 'BUY' ? 'action-buy' : 'action-sell'}`}>{t.side}</span></td>
                    <td className="num">{t.quantity}</td>
                    <td className="num">{fmtPrice(t.price)}</td>
                    <td className="num">{fmtMoney(t.gross_value)}</td>
                    <td className="num muted">{fmtMoney(t.commission)}</td>
                    <td className={`num ${signClass(t.pnl)}`}>
                      {t.pnl !== null ? `${fmtMoney(t.pnl)} (${fmtSigned(t.pnl_pct, '%')})` : '—'}
                    </td>
                    <td className="muted">{t.reason}</td>
                  </tr>
                ))
              ) : (
                <tr><td colSpan="9" className="empty-cell">No trades executed yet</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
