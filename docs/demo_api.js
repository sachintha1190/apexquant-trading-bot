/* Client-side API adapter for GitHub Pages static demo mode.
 * Intercepts /api/* fetch calls so the exact same dashboard UI runs 100%
 * inside the browser with localStorage paper trading & client-side backtesting.
 */
(function () {
  const SNAP = window.APEXQUANT_SNAPSHOT;
  if (!SNAP) {
    console.error("APEXQUANT_SNAPSHOT missing");
    return;
  }

  const STORAGE_KEY = "apexquant_demo_state_v1";
  const REAL_FETCH = window.fetch.bind(window);

  function nowIso() {
    return new Date().toISOString().replace("T", " ").slice(0, 19);
  }

  function defaultState() {
    const cap = 100000;
    return {
      cash: cap,
      initial_capital: cap,
      peak_equity: cap,
      day_start_equity: cap,
      positions: [],
      trades: [],
      equity_curve: [{ timestamp: nowIso(), equity: cap, cash: cap, invested: 0 }],
      watchlist: [...SNAP.watchlist],
      settings: { ...SNAP.settings },
      logs: [
        { timestamp: nowIso(), level: "INFO", message: "GitHub Pages static demo active (real market snapshot loaded)" },
        { timestamp: nowIso(), level: "INFO", message: "Paper trades & settings persist locally in your browser" },
        { timestamp: nowIso(), level: "INFO", message: "Run ./run.sh or python3 run.py locally for live Yahoo Finance auto-scanning" },
      ],
      scan_count: 1,
    };
  }

  function loadState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed.cash === "number") return parsed;
      }
    } catch (_) {}
    return defaultState();
  }

  function saveState(st) {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(st)); } catch (_) {}
  }

  const mem = loadState();

  function addLog(level, message) {
    mem.logs.unshift({ timestamp: nowIso(), level, message });
    mem.logs = mem.logs.slice(0, 80);
    saveState(mem);
  }

  function priceOf(sym) {
    const a = SNAP.analyses[sym];
    return a?.technical?.indicators?.price || 0;
  }

  function snapshotEquity() {
    const invested = mem.positions.reduce((acc, p) => acc + p.quantity * p.current_price, 0);
    const equity = mem.cash + invested;
    if (equity > mem.peak_equity) mem.peak_equity = equity;
    mem.equity_curve.push({
      timestamp: nowIso(),
      equity: Number(equity.toFixed(2)),
      cash: Number(mem.cash.toFixed(2)),
      invested: Number(invested.toFixed(2)),
    });
    if (mem.equity_curve.length > 200) mem.equity_curve.shift();
  }

  function portfolioSummary() {
    let invested = 0;
    let unrealized = 0;
    const positions = mem.positions.map((p) => {
      const cp = priceOf(p.symbol) || p.current_price;
      p.current_price = cp;
      const mv = p.quantity * cp;
      const upnl = (cp - p.entry_price) * p.quantity;
      const upnl_pct = p.entry_price > 0 ? ((cp / p.entry_price) - 1) * 100 : 0;
      invested += mv;
      unrealized += upnl;
      return {
        ...p,
        market_value: Number(mv.toFixed(2)),
        unrealized_pnl: Number(upnl.toFixed(2)),
        unrealized_pnl_pct: Number(upnl_pct.toFixed(2)),
      };
    });
    const equity = mem.cash + invested;
    const initial = mem.initial_capital;
    const total_pnl = equity - initial;
    const daily_pnl = equity - mem.day_start_equity;
    const dd_pct = mem.peak_equity > 0 ? ((equity - mem.peak_equity) / mem.peak_equity) * 100 : 0;
    const closed = mem.trades.filter((t) => t.side === "SELL" && t.pnl !== null);
    const wins = closed.filter((t) => t.pnl > 0);
    const losses = closed.filter((t) => t.pnl <= 0);
    const grossW = wins.reduce((s, t) => s + t.pnl, 0);
    const grossL = Math.abs(losses.reduce((s, t) => s + t.pnl, 0));
    const realized = closed.reduce((s, t) => s + t.pnl, 0);
    return {
      initial_capital: initial,
      cash: Number(mem.cash.toFixed(2)),
      invested: Number(invested.toFixed(2)),
      equity: Number(equity.toFixed(2)),
      peak_equity: Number(mem.peak_equity.toFixed(2)),
      total_pnl: Number(total_pnl.toFixed(2)),
      total_pnl_pct: Number(((total_pnl / initial) * 100).toFixed(2)),
      daily_pnl: Number(daily_pnl.toFixed(2)),
      daily_pnl_pct: Number(((daily_pnl / mem.day_start_equity) * 100).toFixed(2)),
      unrealized_pnl: Number(unrealized.toFixed(2)),
      realized_pnl: Number(realized.toFixed(2)),
      drawdown_pct: Number(dd_pct.toFixed(2)),
      win_rate_pct: closed.length ? Number(((wins.length / closed.length) * 100).toFixed(1)) : 0,
      profit_factor: grossL > 0 ? Number((grossW / grossL).toFixed(2)) : (grossW > 0 ? Number(grossW.toFixed(2)) : 0),
      total_closed_trades: closed.length,
      positions,
      trades: mem.trades,
      equity_curve: mem.equity_curve,
    };
  }

  function execOrder(symbol, side, quantity, stopLoss, takeProfit, reason) {
    const sym = symbol.toUpperCase();
    const px = priceOf(sym);
    if (!px) throw new Error(`No snapshot price for ${sym}`);
    const slip = (mem.settings.slippage_bps || 3) / 10000;
    const comm = (mem.settings.commission_bps || 5) / 10000;
    const fill = side === "BUY" ? px * (1 + slip) : px * (1 - slip);
    let pnl = null;
    let pnl_pct = null;
    let qty = Number(quantity);
    let gross = fill * qty;
    let fee = gross * comm;

    if (side === "BUY") {
      if (gross + fee > mem.cash) throw new Error(`Insufficient cash ($${mem.cash.toFixed(2)} available)`);
      const ex = mem.positions.find((p) => p.symbol === sym);
      if (ex) {
        const newQ = ex.quantity + qty;
        ex.entry_price = (ex.quantity * ex.entry_price + qty * fill) / newQ;
        ex.quantity = Number(newQ.toFixed(6));
        ex.current_price = fill;
        if (stopLoss) ex.stop_loss = stopLoss;
        if (takeProfit) ex.take_profit = takeProfit;
      } else {
        const ac = SNAP.analyses[sym]?.asset_class || "equity";
        mem.positions.unshift({
          symbol: sym,
          asset_class: ac,
          quantity: Number(qty.toFixed(6)),
          entry_price: Number(fill.toFixed(4)),
          current_price: Number(fill.toFixed(4)),
          stop_loss: stopLoss || null,
          take_profit: takeProfit || null,
          opened_at: nowIso(),
          reason,
        });
      }
      mem.cash -= gross + fee;
    } else {
      const idx = mem.positions.findIndex((p) => p.symbol === sym);
      if (idx === -1) throw new Error(`No open position in ${sym}`);
      const ex = mem.positions[idx];
      qty = Math.min(qty, ex.quantity);
      gross = fill * qty;
      fee = gross * comm;
      pnl = (fill - ex.entry_price) * qty - fee;
      pnl_pct = ((fill / ex.entry_price) - 1) * 100;
      if (qty >= ex.quantity * 0.9999) mem.positions.splice(idx, 1);
      else ex.quantity = Number((ex.quantity - qty).toFixed(6));
      mem.cash += gross - fee;
    }

    const trade = {
      symbol: sym,
      side,
      quantity: Number(qty.toFixed(6)),
      price: Number(fill.toFixed(4)),
      fill_price: Number(fill.toFixed(4)),
      gross_value: Number(gross.toFixed(2)),
      commission: Number(fee.toFixed(2)),
      pnl: pnl !== null ? Number(pnl.toFixed(2)) : null,
      pnl_pct: pnl_pct !== null ? Number(pnl_pct.toFixed(2)) : null,
      reason,
      timestamp: nowIso(),
    };
    mem.trades.unshift(trade);
    mem.trades = mem.trades.slice(0, 120);
    snapshotEquity();
    addLog("TRADE", `${side} ${qty.toFixed(3)} ${sym} @ $${fill.toFixed(2)}${pnl !== null ? ` | PnL $${pnl.toFixed(2)}` : ""}`);
    saveState(mem);
    return trade;
  }

  function runClientBacktest(req) {
    const sym = String(req.symbol || "AAPL").toUpperCase();
    const an = SNAP.analyses[sym];
    if (!an || !an.technical?.series?.close?.length) {
      throw new Error(`Symbol ${sym} not in static snapshot. Choose one of the 16 watchlist symbols or run locally.`);
    }
    const s = an.technical.series;
    const n = s.close.length;
    const cap = Number(req.initial_capital || 100000);
    const riskPct = Number(req.risk_per_trade_pct || 1.5);
    const slMult = Number(req.atr_stop_mult || 2.0);
    const rr = Number(req.tp_rr_ratio || 2.5);
    const trailing = Boolean(req.use_trailing_stop);
    const strat = req.strategy || "composite_ta";

    const ema = (arr, span) => {
      const k = 2 / (span + 1);
      const out = [arr[0]];
      for (let i = 1; i < arr.length; i++) out.push(arr[i] * k + out[i - 1] * (1 - k));
      return out;
    };
    const ema9 = ema(s.close, 9);
    const ema21 = ema(s.close, 21);

    const slip = 0.0003;
    const comm = 0.0005;
    let cash = cap;
    let qty = 0;
    let entryPx = 0;
    let sl = 0;
    let tp = 0;
    let hiPx = 0;
    let entryDate = "";
    const trades = [];
    const curve = [];
    const startIdx = Math.min(25, Math.floor(n * 0.15));
    const bhStart = s.close[startIdx];

    for (let i = startIdx; i < n; i++) {
      const px = s.close[i];
      const hi = s.high[i];
      const lo = s.low[i];
      const prevPx = s.close[i - 1];
      const atr = Math.max(Math.abs(hi - lo) * 1.1, px * 0.012);

      let sc = 0;
      if (strat === "trend_following") {
        sc += ema9[i - 1] > ema21[i - 1] ? 35 : -35;
        sc += prevPx > (s.sma50[i - 1] || prevPx) ? 35 : -35;
        sc += s.supertrend_dir[i - 1] === 1 ? 30 : -30;
      } else if (strat === "mean_reversion") {
        const rsi = s.rsi14[i - 1] ?? 50;
        sc += rsi < 35 ? 45 : (rsi < 45 ? 18 : (rsi > 70 ? -45 : 0));
        sc += prevPx < (s.bb_lower[i - 1] || 0) ? 40 : (prevPx > (s.bb_upper[i - 1] || Infinity) ? -40 : 0);
      } else if (strat === "breakout") {
        const win = s.high.slice(Math.max(0, i - 20), i);
        const lwin = s.low.slice(Math.max(0, i - 20), i);
        const h20 = Math.max(...win);
        const l20 = Math.min(...lwin);
        sc = prevPx >= h20 * 0.999 ? 55 : (prevPx <= l20 * 1.001 ? -55 : 0);
      } else {
        const rsi = s.rsi14[i - 1] ?? 50;
        sc += ema9[i - 1] > ema21[i - 1] ? 22 : -22;
        sc += prevPx > (s.sma50[i - 1] || prevPx) ? 20 : -20;
        sc += s.supertrend_dir[i - 1] === 1 ? 18 : -18;
        sc += (s.macd[i - 1] || 0) > (s.macd_signal[i - 1] || 0) ? 20 : -20;
        sc += rsi < 32 ? 25 : (rsi > 72 ? -22 : (rsi >= 50 ? 10 : -10));
      }

      if (qty > 0) {
        hiPx = Math.max(hiPx, hi);
        if (trailing && hiPx >= entryPx + atr) {
          sl = Math.max(sl, hiPx - atr * Math.max(slMult, 1.8));
        }
        let reason = null;
        let exitPx = px;
        if (lo <= sl) { exitPx = sl * (1 - slip); reason = "Stop-Loss"; }
        else if (hi >= tp) { exitPx = tp * (1 - slip); reason = "Take-Profit"; }
        else if (sc <= -18) { exitPx = px * (1 - slip); reason = "Signal Exit"; }
        if (reason) {
          const fee = exitPx * qty * comm;
          cash += exitPx * qty - fee;
          const pnl = (exitPx - entryPx) * qty - fee;
          trades.push({
            entry_date: entryDate,
            exit_date: s.dates[i],
            entry_price: Number(entryPx.toFixed(4)),
            exit_price: Number(exitPx.toFixed(4)),
            quantity: Number(qty.toFixed(4)),
            pnl: Number(pnl.toFixed(2)),
            pnl_pct: Number((((exitPx / entryPx) - 1) * 100).toFixed(2)),
            reason,
          });
          qty = 0;
        }
      }

      if (qty === 0 && sc >= 20) {
        const fill = px * (1 + slip);
        const stopDist = atr * slMult;
        const q = Math.min((cash * (riskPct / 100)) / stopDist, (cash * 0.95) / fill);
        const cost = q * fill * (1 + comm);
        if (q > 0 && cost <= cash) {
          cash -= cost;
          qty = q;
          entryPx = fill;
          sl = Math.max(0.0001, fill - stopDist);
          tp = fill + stopDist * rr;
          hiPx = fill;
          entryDate = s.dates[i];
        }
      }

      curve.push({
        date: s.dates[i],
        equity: Number((cash + qty * px).toFixed(2)),
        buy_hold: Number((cap * (px / bhStart)).toFixed(2)),
      });
    }

    if (qty > 0) {
      const exitPx = s.close[n - 1] * (1 - slip);
      const fee = exitPx * qty * comm;
      cash += exitPx * qty - fee;
      trades.push({
        entry_date: entryDate,
        exit_date: s.dates[n - 1],
        entry_price: Number(entryPx.toFixed(4)),
        exit_price: Number(exitPx.toFixed(4)),
        quantity: Number(qty.toFixed(4)),
        pnl: Number((((exitPx - entryPx) * qty) - fee).toFixed(2)),
        pnl_pct: Number((((exitPx / entryPx) - 1) * 100).toFixed(2)),
        reason: "End of Period",
      });
      curve[curve.length - 1].equity = Number(cash.toFixed(2));
    }

    const eqs = curve.map((c) => c.equity);
    const finalEq = eqs[eqs.length - 1];
    const totalRet = ((finalEq / cap) - 1) * 100;
    const bhRet = ((s.close[n - 1] / bhStart) - 1) * 100;
    const rets = eqs.slice(1).map((v, i) => (v - eqs[i]) / Math.max(eqs[i], 1));
    const mean = rets.reduce((a, b) => a + b, 0) / Math.max(rets.length, 1);
    const std = Math.sqrt(rets.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(rets.length, 1));
    const down = rets.filter((r) => r < 0);
    const dstd = Math.sqrt(down.reduce((a, b) => a + b * b, 0) / Math.max(down.length, 1));
    let peak = eqs[0], maxDD = 0;
    for (const e of eqs) { peak = Math.max(peak, e); maxDD = Math.min(maxDD, ((e - peak) / peak) * 100); }
    const wins = trades.filter((t) => t.pnl > 0);
    const losses = trades.filter((t) => t.pnl <= 0);
    const gw = wins.reduce((a, t) => a + t.pnl, 0);
    const gl = Math.abs(losses.reduce((a, t) => a + t.pnl, 0));

    return {
      symbol: sym,
      strategy: strat,
      bars_tested: curve.length,
      start_date: s.dates[startIdx],
      end_date: s.dates[n - 1],
      metrics: {
        initial_capital: cap,
        final_equity: Number(finalEq.toFixed(2)),
        total_return_pct: Number(totalRet.toFixed(2)),
        buy_hold_return_pct: Number(bhRet.toFixed(2)),
        alpha_pct: Number((totalRet - bhRet).toFixed(2)),
        sharpe_ratio: std > 0 ? Number(((mean / std) * Math.sqrt(252)).toFixed(2)) : 0,
        sortino_ratio: dstd > 0 ? Number(((mean / dstd) * Math.sqrt(252)).toFixed(2)) : 0,
        max_drawdown_pct: Number(maxDD.toFixed(2)),
        total_trades: trades.length,
        win_rate_pct: trades.length ? Number(((wins.length / trades.length) * 100).toFixed(1)) : 0,
        profit_factor: gl > 0 ? Number((gw / gl).toFixed(2)) : (gw > 0 ? Number(gw.toFixed(2)) : 0),
      },
      equity_curve: curve,
      trades,
    };
  }

  function jsonResp(obj, status = 200) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }

  window.fetch = async function (input, init = {}) {
    const urlStr = typeof input === "string" ? input : input.url;
    if (!urlStr || !urlStr.startsWith("/api/")) {
      return REAL_FETCH(input, init);
    }

    const method = (init.method || "GET").toUpperCase();
    const url = new URL(urlStr, window.location.origin);
    const path = url.pathname;
    const body = init.body ? JSON.parse(init.body) : {};

    try {
      if (path === "/api/overview") {
        const activeSyms = new Set(mem.watchlist.map((w) => w.symbol));
        return jsonResp({
          status: {
            running: true,
            scanning: false,
            auto_trade_enabled: Boolean(mem.settings.auto_trade_enabled),
            scan_interval_seconds: mem.settings.scan_interval_seconds,
            scan_count: mem.scan_count,
            last_scan_at: `${(SNAP.macro?.updated_at || "").slice(0, 16).replace("T", " ")} UTC (Snapshot)`,
            watchlist_count: mem.watchlist.length,
            settings: mem.settings,
          },
          portfolio: portfolioSummary(),
          macro: SNAP.macro,
          signals: SNAP.signals.filter((s) => activeSyms.has(s.symbol)),
          watchlist: mem.watchlist,
          logs: mem.logs,
        });
      }
      if (path.startsWith("/api/analyze/")) {
        const sym = decodeURIComponent(path.replace("/api/analyze/", "")).toUpperCase();
        const an = SNAP.analyses[sym];
        if (!an) return jsonResp({ detail: `${sym} is not in the static snapshot. Run locally (./run.sh) for any ticker.` }, 404);
        return jsonResp(an);
      }
      if (path === "/api/bot/scan" && method === "POST") {
        mem.scan_count += 1;
        addLog("INFO", "Refreshed snapshot view (run ./run.sh locally for live Yahoo Finance scans)");
        return jsonResp({ ok: true });
      }
      if ((path === "/api/bot/start" || path === "/api/bot/stop") && method === "POST") {
        return jsonResp({ ok: true });
      }
      if (path === "/api/settings" && method === "PATCH") {
        Object.assign(mem.settings, body.settings || {});
        addLog("INFO", "Updated demo settings (stored in browser)");
        saveState(mem);
        return jsonResp({ ok: true, settings: mem.settings });
      }
      if (path === "/api/orders" && method === "POST") {
        const sym = String(body.symbol || "").toUpperCase();
        const px = priceOf(sym);
        const qty = body.quantity || (body.notional_usd ? body.notional_usd / px : 0);
        const execution = execOrder(sym, body.side, qty, body.stop_loss, body.take_profit, body.reason || "Demo trade");
        return jsonResp({ ok: true, execution, portfolio: portfolioSummary() });
      }
      if (path.startsWith("/api/positions/") && path.endsWith("/close") && method === "POST") {
        const sym = decodeURIComponent(path.split("/")[3]).toUpperCase();
        const pos = mem.positions.find((p) => p.symbol === sym);
        if (!pos) return jsonResp({ detail: `No open position in ${sym}` }, 404);
        const execution = execOrder(sym, "SELL", pos.quantity, null, null, "Manual close");
        return jsonResp({ ok: true, execution, portfolio: portfolioSummary() });
      }
      if (path === "/api/account/reset" && method === "POST") {
        const fresh = defaultState();
        Object.assign(mem, fresh);
        saveState(mem);
        return jsonResp({ ok: true, portfolio: portfolioSummary() });
      }
      if (path === "/api/backtest" && method === "POST") {
        return jsonResp(runClientBacktest(body));
      }
      if (path.startsWith("/api/watchlist/") && method === "DELETE") {
        const sym = decodeURIComponent(path.replace("/api/watchlist/", "")).toUpperCase();
        mem.watchlist = mem.watchlist.filter((w) => w.symbol !== sym);
        saveState(mem);
        return jsonResp({ ok: true });
      }
      if (path === "/api/watchlist" && method === "POST") {
        return jsonResp({ detail: "Adding custom live symbols requires running the Python bot locally (./run.sh)." }, 400);
      }
      return jsonResp({ detail: "Not available in static demo" }, 404);
    } catch (err) {
      return jsonResp({ detail: err.message || String(err) }, 400);
    }
  };
})();
