import { useState } from 'react';
import { fmtMoney, fmtPrice, fmtSigned, signClass } from '../api';
import { CandlestickChart, MacdChart, RsiChart } from './Charts';

function PillarBar({ label, score }) {
  const s = Math.max(-100, Math.min(100, Number(score || 0)));
  const half = Math.abs(s) / 2;
  const left = s >= 0 ? 50 : 50 - half;
  const color = s >= 15 ? 'var(--bull)' : (s <= -15 ? 'var(--bear)' : 'var(--amber)');
  return (
    <div className="pillar-row">
      <span className="muted">{label}</span>
      <div className="pillar-track">
        <div className="pillar-fill" style={{ left: `${left}%`, width: `${half}%`, background: color }} />
      </div>
      <span className={`num ${signClass(s)}`}>{fmtSigned(s)}</span>
    </div>
  );
}

function Kv({ label, value }) {
  return (
    <div className="kv-row">
      <span>{label}</span>
      <strong>{value ?? '—'}</strong>
    </div>
  );
}

export function AnalysisPanel({
  analysis,
  symbol,
  loading,
  ticks,
  onAnalyze,
  onPlaceOrder,
  onClosePosition,
}) {
  const [querySym, setQuerySym] = useState(symbol || 'AAPL');
  const [period, setPeriod] = useState('1y');
  const [interval, setInterval] = useState('1d');
  const [subtab, setSubtab] = useState('ta');
  const [notional, setNotional] = useState('');
  const [hoverIdx, setHoverIdx] = useState(null);
  const [overlays, setOverlays] = useState({
    sma20: true,
    sma50: true,
    sma200: false,
    bb: false,
    supertrend: false,
    levels: true,
  });

  const handleSearch = (e) => {
    e.preventDefault();
    if (querySym.trim()) onAnalyze(querySym.trim().toUpperCase(), period, interval);
  };

  const toggleOverlay = (key) => setOverlays((prev) => ({ ...prev, [key]: !prev[key] }));

  const ind = analysis?.technical?.indicators || {};
  const sig = analysis?.signal;
  const plan = sig?.trade_plan;
  const liveTick = analysis ? ticks[analysis.symbol] : null;
  const displayPrice = liveTick?.price ?? ind.price;
  const series = analysis?.technical?.series;

  return (
    <div>
      <div className="inline-row" style={{ justifyContent: 'space-between', marginBottom: 14 }}>
        <form className="inline-row" onSubmit={handleSearch}>
          <input
            className="input input-sm mono"
            value={querySym}
            onChange={(e) => setQuerySym(e.target.value)}
            placeholder="AAPL, BTC-USD, EURUSD=X"
          />
          <select className="select select-sm" value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="3mo">3M</option>
            <option value="6mo">6M</option>
            <option value="1y">1Y</option>
            <option value="2y">2Y</option>
          </select>
          <select className="select select-sm" value={interval} onChange={(e) => setInterval(e.target.value)}>
            <option value="1d">1D</option>
            <option value="1h">1H</option>
          </select>
          <button type="submit" className="btn btn-primary btn-sm" disabled={loading}>
            {loading ? 'Analyzing…' : 'Analyze'}
          </button>
        </form>

        <div className="filter-pills">
          {['sma20', 'sma50', 'sma200', 'bb', 'supertrend', 'levels'].map((k) => (
            <button
              key={k}
              type="button"
              className={`filter-pill ${overlays[k] ? 'active' : ''}`}
              onClick={() => toggleOverlay(k)}
            >
              {k.toUpperCase()}
            </button>
          ))}
        </div>
      </div>

      {!analysis ? (
        <div className="panel"><div className="empty-cell">{loading ? 'Loading analysis…' : 'Search any symbol to analyze'}</div></div>
      ) : (
        <>
          <div className="analysis-grid">
            <div className="panel">
              <div className="panel-header">
                <div className="inline-row">
                  <h2>{analysis.symbol} — {analysis.name}</h2>
                  <span className={`mono ${liveTick?.direction === 'up' ? 'tick-up' : (liveTick?.direction === 'down' ? 'tick-down' : '')}`} style={{ fontSize: 18, fontWeight: 600 }}>
                    {fmtMoney(displayPrice)}
                  </span>
                  <span className={`mono ${signClass(liveTick?.change_1d_pct ?? ind.change_1d_pct)}`}>
                    {fmtSigned(liveTick?.change_1d_pct ?? ind.change_1d_pct, '%')}
                  </span>
                  <span className={`source-badge ${analysis.data_source}`}>{analysis.data_source}</span>
                </div>
                <div className="mono muted" style={{ fontSize: 11 }}>
                  {hoverIdx !== null && series?.dates?.[hoverIdx]
                    ? `${series.dates[hoverIdx]} O:${fmtPrice(series.open[hoverIdx])} H:${fmtPrice(series.high[hoverIdx])} L:${fmtPrice(series.low[hoverIdx])} C:${fmtPrice(series.close[hoverIdx])}`
                    : 'Hover chart for OHLC'}
                </div>
              </div>
              <div className="panel-body">
                <div className="canvas-box canvas-main">
                  <CandlestickChart
                    series={series}
                    levels={analysis.technical.levels}
                    overlays={overlays}
                    livePrice={liveTick?.price}
                    hoverIdx={hoverIdx}
                    onHover={setHoverIdx}
                  />
                </div>
                <div style={{ marginTop: 10, paddingTop: 8, borderTop: '1px solid var(--border-subtle)' }}>
                  <div className="inline-row" style={{ justifyContent: 'space-between', fontSize: 11, color: 'var(--text-muted)', marginBottom: 4 }}>
                    <span>RSI (14)</span><span className="mono">{ind.rsi14 ?? '—'}</span>
                  </div>
                  <div className="canvas-box canvas-sub"><RsiChart series={series} hoverIdx={hoverIdx} /></div>
                </div>
                <div style={{ marginTop: 10, paddingTop: 8, borderTop: '1px solid var(--border-subtle)' }}>
                  <div className="inline-row" style={{ justifyContent: 'space-between', fontSize: 11, color: 'var(--text-muted)', marginBottom: 4 }}>
                    <span>MACD (12, 26, 9)</span><span className="mono">{ind.macd ?? '—'} / {ind.macd_signal ?? '—'}</span>
                  </div>
                  <div className="canvas-box canvas-sub"><MacdChart series={series} /></div>
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <h2>Composite Signal &amp; Order Ticket</h2>
                <span className="mono muted">Conf {sig.confidence.toFixed(0)}%</span>
              </div>
              <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <div className="inline-row" style={{ justifyContent: 'space-between' }}>
                  <div className={sig.action.includes('BUY') ? 'bull' : (sig.action.includes('SELL') ? 'bear' : 'neutral')} style={{ fontSize: 22, fontWeight: 700 }}>
                    {sig.action}
                  </div>
                  <div className={`mono ${signClass(sig.composite_score)}`} style={{ fontSize: 26, fontWeight: 700 }}>
                    {fmtSigned(sig.composite_score)}
                  </div>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <PillarBar label={`Technical (${Math.round(sig.weights.technical * 100)}%)`} score={sig.scores.technical} />
                  <PillarBar label={`Fundamental (${Math.round(sig.weights.fundamental * 100)}%)`} score={sig.scores.fundamental} />
                  <PillarBar label={`Macro (${Math.round(sig.weights.macro * 100)}%)`} score={sig.scores.macro} />
                </div>

                <div className="trade-plan-grid">
                  <div><span className="tp-lbl">Entry</span><strong className="mono">{fmtPrice(displayPrice)}</strong></div>
                  <div><span className="tp-lbl">Stop-Loss</span><strong className="mono bear">{fmtPrice(plan.stop_loss)}</strong></div>
                  <div><span className="tp-lbl">Target 1</span><strong className="mono bull">{fmtPrice(plan.take_profit_1)}</strong></div>
                  <div><span className="tp-lbl">Target 2</span><strong className="mono bull">{fmtPrice(plan.take_profit_2)}</strong></div>
                  <div><span className="tp-lbl">Suggested Qty</span><strong className="mono">{plan.suggested_qty}</strong></div>
                  <div><span className="tp-lbl">Max Risk</span><strong className="mono">{fmtMoney(plan.max_risk_usd)}</strong></div>
                </div>

                <div className="inline-row">
                  <input
                    type="number"
                    className="input input-sm mono"
                    style={{ flex: 1 }}
                    placeholder={`Default ~${fmtMoney(plan.suggested_notional_usd, 0)}`}
                    value={notional}
                    onChange={(e) => setNotional(e.target.value)}
                  />
                  <button
                    className="btn btn-bull btn-sm"
                    onClick={() => onPlaceOrder({
                      symbol: analysis.symbol,
                      side: 'BUY',
                      ...(Number(notional) > 0 ? { notional_usd: Number(notional) } : { quantity: plan.suggested_qty }),
                      stop_loss: plan.stop_loss,
                      take_profit: plan.take_profit_1,
                      reason: `Manual buy (${sig.action})`,
                    })}
                  >
                    Paper Buy
                  </button>
                  <button className="btn btn-bear btn-sm" onClick={() => onClosePosition(analysis.symbol)}>
                    Sell All
                  </button>
                </div>

                <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: 5 }}>
                  {(sig.rationale || []).map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </div>
            </div>
          </div>

          {/* Detail Subtabs */}
          <div className="panel">
            <div className="subtab-bar">
              <button className={`subtab ${subtab === 'ta' ? 'active' : ''}`} onClick={() => setSubtab('ta')}>
                Technical Analysis
              </button>
              <button className={`subtab ${subtab === 'fa' ? 'active' : ''}`} onClick={() => setSubtab('fa')}>
                Fundamental Analysis
              </button>
              <button className={`subtab ${subtab === 'levels' ? 'active' : ''}`} onClick={() => setSubtab('levels')}>
                Levels, Patterns &amp; Sentiment
              </button>
            </div>
            <div className="panel-body">
              {subtab === 'ta' && (
                <>
                  <div className="metrics-groups" style={{ marginBottom: 14 }}>
                    <PillarBar label="Trend" score={analysis.technical.sub_scores?.trend} />
                    <PillarBar label="Momentum" score={analysis.technical.sub_scores?.momentum} />
                    <PillarBar label="Volatility" score={analysis.technical.sub_scores?.volatility} />
                    <PillarBar label="Volume" score={analysis.technical.sub_scores?.volume} />
                    <PillarBar label="Structure" score={analysis.technical.sub_scores?.structure} />
                  </div>
                  <div className="metrics-groups">
                    <div className="metric-group">
                      <h3>Trend</h3>
                      <Kv label="SMA 20 / 50 / 200" value={`${fmtPrice(ind.sma20)} / ${fmtPrice(ind.sma50)} / ${fmtPrice(ind.sma200)}`} />
                      <Kv label="EMA 9 / 21 / 55" value={`${fmtPrice(ind.ema9)} / ${fmtPrice(ind.ema21)} / ${fmtPrice(ind.ema55)}`} />
                      <Kv label="Cross Status" value={ind.cross_status} />
                      <Kv label="ADX / +DI / -DI" value={`${ind.adx14} / ${ind.plus_di} / ${ind.minus_di}`} />
                      <Kv label="Supertrend" value={`${fmtPrice(ind.supertrend)} (${ind.supertrend_dir})`} />
                      <Kv label="Parabolic SAR" value={`${fmtPrice(ind.parabolic_sar)} (${ind.sar_dir})`} />
                    </div>
                    <div className="metric-group">
                      <h3>Momentum</h3>
                      <Kv label="RSI (14) / (7)" value={`${ind.rsi14} / ${ind.rsi7}`} />
                      <Kv label="MACD / Signal" value={`${ind.macd} / ${ind.macd_signal}`} />
                      <Kv label="Stochastic %K / %D" value={`${ind.stoch_k} / ${ind.stoch_d}`} />
                      <Kv label="Stoch RSI" value={ind.stoch_rsi} />
                      <Kv label="Williams %R" value={ind.williams_r} />
                      <Kv label="CCI (20)" value={ind.cci20} />
                      <Kv label="ROC 12D / 24D" value={`${ind.roc12}% / ${ind.roc24}%`} />
                    </div>
                    <div className="metric-group">
                      <h3>Volatility &amp; Volume</h3>
                      <Kv label="ATR (14)" value={`${fmtPrice(ind.atr14)} (${ind.atr_pct}%)`} />
                      <Kv label="BB Width / %B" value={`${ind.bb_width_pct}% / ${ind.bb_pct_b}`} />
                      <Kv label="TTM Squeeze" value={ind.ttm_squeeze ? 'ACTIVE' : 'Off'} />
                      <Kv label="OBV Trend" value={ind.obv_trend} />
                      <Kv label="VWAP (20)" value={fmtPrice(ind.vwap20)} />
                      <Kv label="CMF (20)" value={ind.cmf20 ?? 'N/A'} />
                    </div>
                  </div>
                </>
              )}
              {subtab === 'fa' && (
                <>
                  <div className="metrics-groups" style={{ marginBottom: 14 }}>
                    <PillarBar label="Valuation" score={analysis.fundamental.sub_scores?.valuation} />
                    <PillarBar label="Profitability" score={analysis.fundamental.sub_scores?.profitability} />
                    <PillarBar label="Growth" score={analysis.fundamental.sub_scores?.growth} />
                    <PillarBar label="Health" score={analysis.fundamental.sub_scores?.health} />
                    <PillarBar label="Sentiment" score={analysis.fundamental.sub_scores?.sentiment} />
                  </div>
                  <div className="metrics-groups">
                    {Object.entries(analysis.fundamental.metrics || {}).map(([group, items]) => (
                      <div key={group} className="metric-group">
                        <h3>{group}</h3>
                        {items.map((it) => <Kv key={it.label} label={it.label} value={it.value} />)}
                      </div>
                    ))}
                  </div>
                </>
              )}
              {subtab === 'levels' && (
                <div>
                  <div className="metrics-groups" style={{ marginBottom: 14 }}>
                    <div className="metric-group">
                      <h3>Pivot Points</h3>
                      {Object.entries(analysis.technical.levels?.pivots || {}).map(([k, v]) => (
                        <Kv key={k} label={k.toUpperCase()} value={fmtPrice(v)} />
                      ))}
                    </div>
                    <div className="metric-group">
                      <h3>Fibonacci Retracement</h3>
                      {Object.entries(analysis.technical.levels?.fibonacci || {}).map(([k, v]) => (
                        <Kv key={k} label={k} value={fmtPrice(v)} />
                      ))}
                    </div>
                    <div className="metric-group">
                      <h3>Patterns &amp; Divergence</h3>
                      <Kv
                        label="RSI Divergence"
                        value={analysis.technical.divergence ? `${analysis.technical.divergence.type}` : 'None'}
                      />
                      {(analysis.technical.patterns || []).map((p, i) => (
                        <Kv key={i} label={p.name} value={`${p.bias.toUpperCase()} — ${p.note}`} />
                      ))}
                    </div>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {(analysis.fundamental.news_sentiment?.items || []).map((n, i) => (
                      <div key={i} className="news-item">
                        <div>
                          <a href={n.link || '#'} target="_blank" rel="noreferrer">{n.title}</a>
                          <div className="muted" style={{ fontSize: 11 }}>{n.publisher} · {n.published}</div>
                        </div>
                        <span className={`action-badge ${n.sentiment === 'bullish' ? 'action-buy' : (n.sentiment === 'bearish' ? 'action-sell' : 'action-hold')}`}>
                          {n.sentiment}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
