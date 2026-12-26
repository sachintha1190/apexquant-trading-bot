import { useState } from 'react';
import { apiRequest, fmtMoney, fmtPrice, fmtSigned, signClass } from '../api';
import { EquityCurveChart } from './Charts';

export function BacktestPanel({ onNotify }) {
  const [form, setForm] = useState({
    symbol: 'AAPL',
    strategy: 'composite_ta',
    period: '2y',
    initial_capital: 100000,
    risk_per_trade_pct: 1.5,
    atr_stop_mult: 2.0,
    tp_rr_ratio: 2.5,
    use_trailing_stop: true,
  });
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);

  const run = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await apiRequest('/api/backtest', {
        method: 'POST',
        body: JSON.stringify({
          ...form,
          symbol: form.symbol.trim().toUpperCase(),
          initial_capital: Number(form.initial_capital),
          risk_per_trade_pct: Number(form.risk_per_trade_pct),
          atr_stop_mult: Number(form.atr_stop_mult),
          tp_rr_ratio: Number(form.tp_rr_ratio),
        }),
      });
      setResult(res);
      onNotify(`Backtest complete for ${res.symbol} (${res.metrics.total_trades} trades)`, 'ok');
    } catch (err) {
      onNotify(err.message, 'err');
    } finally {
      setLoading(false);
    }
  };

  const m = result?.metrics;
  const curve = result?.equity_curve || [];

  return (
    <div>
      <div className="panel">
        <div className="panel-header">
          <h2>Strategy Backtester</h2>
          <span className="muted">Zero-lookahead simulation with slippage, commissions &amp; ATR trailing stops</span>
        </div>
        <form className="panel-body bt-form" onSubmit={run}>
          <div className="field">
            <label>Symbol</label>
            <input className="input mono" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} required />
          </div>
          <div className="field">
            <label>Strategy</label>
            <select className="select" value={form.strategy} onChange={(e) => setForm({ ...form, strategy: e.target.value })}>
              <option value="composite_ta">Composite TA</option>
              <option value="trend_following">Trend Following</option>
              <option value="mean_reversion">Mean Reversion</option>
              <option value="breakout">Volatility Breakout</option>
            </select>
          </div>
          <div className="field">
            <label>History</label>
            <select className="select" value={form.period} onChange={(e) => setForm({ ...form, period: e.target.value })}>
              <option value="1y">1 Year</option>
              <option value="2y">2 Years</option>
              <option value="5y">5 Years</option>
            </select>
          </div>
          <div className="field">
            <label>Capital ($)</label>
            <input className="input mono" type="number" value={form.initial_capital} onChange={(e) => setForm({ ...form, initial_capital: e.target.value })} />
          </div>
          <div className="field">
            <label>Risk / Trade (%)</label>
            <input className="input mono" type="number" step="0.1" value={form.risk_per_trade_pct} onChange={(e) => setForm({ ...form, risk_per_trade_pct: e.target.value })} />
          </div>
          <div className="field">
            <label>ATR Stop Mult</label>
            <input className="input mono" type="number" step="0.1" value={form.atr_stop_mult} onChange={(e) => setForm({ ...form, atr_stop_mult: e.target.value })} />
          </div>
          <div className="field">
            <label>Target R:R</label>
            <input className="input mono" type="number" step="0.1" value={form.tp_rr_ratio} onChange={(e) => setForm({ ...form, tp_rr_ratio: e.target.value })} />
          </div>
          <button type="submit" className="btn btn-primary" disabled={loading}>
            {loading ? 'Running…' : 'Run Backtest'}
          </button>
        </form>
      </div>

      {result && m && (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Total Return</span>
              <span className={`kpi-value mono ${signClass(m.total_return_pct)}`}>{fmtSigned(m.total_return_pct, '%')}</span>
              <span className="kpi-sub mono">Final: {fmtMoney(m.final_equity)}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Buy &amp; Hold</span>
              <span className={`kpi-value mono ${signClass(m.buy_hold_return_pct)}`}>{fmtSigned(m.buy_hold_return_pct, '%')}</span>
              <span className="kpi-sub mono">Alpha: {fmtSigned(m.alpha_pct, '%')}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Sharpe / Sortino</span>
              <span className="kpi-value mono">{m.sharpe_ratio.toFixed(2)}</span>
              <span className="kpi-sub mono">Sortino: {m.sortino_ratio.toFixed(2)}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Max Drawdown</span>
              <span className="kpi-value mono bear">{m.max_drawdown_pct.toFixed(2)}%</span>
              <span className="kpi-sub mono">Bars: {result.bars_tested}</span>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Win Rate / PF</span>
              <span className="kpi-value mono">{m.win_rate_pct.toFixed(1)}%</span>
              <span className="kpi-sub mono">PF: {m.profit_factor.toFixed(2)} · {m.total_trades} trades</span>
            </div>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2>{result.symbol} ({result.strategy}) — {result.start_date} to {result.end_date}</h2>
              <span className="muted" style={{ fontSize: 12 }}>Solid: Strategy · Dashed Blue: Buy &amp; Hold</span>
            </div>
            <div className="panel-body">
              <div className="canvas-box canvas-equity">
                <EquityCurveChart
                  primary={curve.map((c) => c.equity)}
                  secondary={curve.map((c) => c.buy_hold)}
                  dates={curve.map((c) => c.date)}
                />
              </div>
            </div>
          </div>

          <div className="panel">
            <div className="panel-header"><h2>Simulated Trades</h2></div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Entry</th><th>Exit</th>
                    <th className="num">Entry Px</th><th className="num">Exit Px</th>
                    <th className="num">Qty</th><th className="num">P&amp;L</th>
                    <th className="num">Return</th><th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {result.trades.map((t, i) => (
                    <tr key={i}>
                      <td className="mono">{t.entry_date}</td>
                      <td className="mono">{t.exit_date}</td>
                      <td className="num">{fmtPrice(t.entry_price)}</td>
                      <td className="num">{fmtPrice(t.exit_price)}</td>
                      <td className="num">{t.quantity}</td>
                      <td className={`num ${signClass(t.pnl)}`}>{fmtMoney(t.pnl)}</td>
                      <td className={`num ${signClass(t.pnl_pct)}`}>{fmtSigned(t.pnl_pct, '%')}</td>
                      <td className="muted">{t.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
