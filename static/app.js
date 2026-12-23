/* ApexQuant Multi-Asset Trading Bot Dashboard SPA */

const state = {
  view: "scanner",
  assetFilter: "all",
  overview: null,
  currentAnalysis: null,
  currentBacktest: null,
  overlays: {
    sma20: true,
    sma50: true,
    sma200: false,
    bb: false,
    supertrend: false,
    levels: true,
  },
  hoverIdx: null,
  refreshTimer: null,
};

// ---------------- Formatting Helpers ----------------
function fmtMoney(v, digits = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  const abs = Math.abs(n);
  const dec = abs > 0 && abs < 5 ? 4 : digits;
  return (n < 0 ? "-$" : "$") + abs.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function fmtPrice(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  const dec = Math.abs(n) < 10 ? 4 : 2;
  return n.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function fmtSigned(v, suffix = "") {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return (n >= 0 ? "+" : "") + n.toFixed(2) + suffix;
}

function clsSign(v) {
  const n = Number(v || 0);
  if (n > 0) return "bull";
  if (n < 0) return "bear";
  return "";
}

function actionClass(action) {
  const a = String(action || "").toLowerCase();
  if (a.includes("strong buy")) return "action-strong-buy";
  if (a.includes("buy")) return "action-buy";
  if (a.includes("strong sell")) return "action-strong-sell";
  if (a.includes("sell")) return "action-sell";
  return "action-hold";
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toast(msg, type = "ok") {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast show ${type}`;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.className = "toast"; }, 3200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

// ---------------- Navigation & Events ----------------
function switchView(view) {
  state.view = view;
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    const active = btn.dataset.view === view;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".view").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `view-${view}`);
  });
  if (view === "analysis" && !state.currentAnalysis) {
    loadAnalysis(document.getElementById("analyze-symbol-input").value || "AAPL");
  }
  if (view === "analysis" && state.currentAnalysis) {
    requestAnimationFrame(() => drawAllAnalysisCharts());
  }
  if (view === "portfolio" && state.overview) {
    requestAnimationFrame(() => drawEquityChart());
  }
  if (view === "backtest" && state.currentBacktest) {
    requestAnimationFrame(() => drawBacktestChart());
  }
}

function initEvents() {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.querySelectorAll(".filter-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll(".filter-pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      state.assetFilter = pill.dataset.class;
      renderScanner();
    });
  });

  document.querySelectorAll(".subtab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".subtab").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".subtab-pane").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      document.getElementById(`subtab-${tab.dataset.subtab}`).classList.add("active");
    });
  });

  document.querySelectorAll("#overlay-toggles input[type=checkbox]").forEach((cb) => {
    cb.addEventListener("change", () => {
      state.overlays[cb.dataset.overlay] = cb.checked;
      if (state.currentAnalysis) drawPriceChart();
    });
  });

  // Topbar controls
  document.getElementById("btn-scan-now").addEventListener("click", async () => {
    try {
      await api("/api/bot/scan", { method: "POST" });
      toast("Market scan started…", "ok");
      setTimeout(loadOverview, 1500);
      setTimeout(loadOverview, 5000);
    } catch (e) {
      toast(e.message, "err");
    }
  });

  document.getElementById("btn-bot-toggle").addEventListener("click", async () => {
    const running = state.overview?.status?.running;
    try {
      await api(running ? "/api/bot/stop" : "/api/bot/start", { method: "POST" });
      toast(running ? "Background loop paused" : "Background loop resumed");
      loadOverview();
    } catch (e) {
      toast(e.message, "err");
    }
  });

  document.getElementById("auto-trade-toggle").addEventListener("change", async (e) => {
    try {
      await api("/api/settings", {
        method: "PATCH",
        body: JSON.stringify({ settings: { auto_trade_enabled: e.target.checked } }),
      });
      toast(e.target.checked ? "Auto-trade enabled (Paper Mode)" : "Auto-trade disabled");
      loadOverview();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Add ticker
  document.getElementById("add-ticker-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("new-ticker-input");
    const sym = input.value.trim().toUpperCase();
    if (!sym) return;
    try {
      await api("/api/watchlist", { method: "POST", body: JSON.stringify({ symbol: sym }) });
      input.value = "";
      toast(`Added ${sym} to watchlist & triggered scan`);
      setTimeout(loadOverview, 2200);
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Deep Analysis search
  document.getElementById("analyze-search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const sym = document.getElementById("analyze-symbol-input").value.trim().toUpperCase();
    if (sym) loadAnalysis(sym);
  });

  // Quick paper buy/sell
  document.getElementById("btn-quick-buy").addEventListener("click", async () => {
    if (!state.currentAnalysis) return;
    const sym = state.currentAnalysis.symbol;
    const plan = state.currentAnalysis.signal.trade_plan;
    const inputVal = parseFloat(document.getElementById("order-notional-input").value);
    const body = {
      symbol: sym,
      side: "BUY",
      stop_loss: plan.stop_loss,
      take_profit: plan.take_profit_1,
      reason: `Manual dashboard buy (${state.currentAnalysis.signal.action})`,
    };
    if (inputVal > 0) body.notional_usd = inputVal;
    else body.quantity = plan.suggested_qty;
    try {
      const res = await api("/api/orders", { method: "POST", body: JSON.stringify(body) });
      toast(`Bought ${res.execution.quantity} ${sym} @ ${fmtMoney(res.execution.fill_price)}`);
      loadOverview();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("btn-quick-sell").addEventListener("click", async () => {
    if (!state.currentAnalysis) return;
    const sym = state.currentAnalysis.symbol;
    try {
      const res = await api(`/api/positions/${encodeURIComponent(sym)}/close`, { method: "POST" });
      toast(`Closed ${sym} | P&L ${fmtMoney(res.execution.pnl)}`);
      loadOverview();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Reset account
  document.getElementById("btn-reset-account").addEventListener("click", async () => {
    if (!confirm("Reset paper account balance to $100,000 and clear all positions/trades?")) return;
    try {
      await api("/api/account/reset", { method: "POST", body: JSON.stringify({ initial_capital: 100000 }) });
      toast("Paper account reset to $100,000");
      loadOverview();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Backtester
  document.getElementById("backtest-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("btn-run-backtest");
    btn.disabled = true;
    btn.textContent = "Running…";
    try {
      const res = await api("/api/backtest", {
        method: "POST",
        body: JSON.stringify({
          symbol: document.getElementById("bt-symbol").value.trim().toUpperCase(),
          strategy: document.getElementById("bt-strategy").value,
          period: document.getElementById("bt-period").value,
          initial_capital: parseFloat(document.getElementById("bt-capital").value),
          risk_per_trade_pct: parseFloat(document.getElementById("bt-risk").value),
          atr_stop_mult: parseFloat(document.getElementById("bt-sl").value),
          tp_rr_ratio: parseFloat(document.getElementById("bt-rr").value),
          use_trailing_stop: document.getElementById("bt-trailing").checked,
        }),
      });
      state.currentBacktest = res;
      renderBacktest(res);
      toast(`Backtest complete for ${res.symbol} (${res.metrics.total_trades} trades)`);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "Run Backtest";
    }
  });

  // Settings
  document.getElementById("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const settings = {};
    new FormData(form).forEach((val, key) => {
      settings[key] = parseFloat(val);
    });
    settings.trailing_stop_enabled = form.querySelector("[name=trailing_stop_enabled]").checked;
    try {
      await api("/api/settings", { method: "PATCH", body: JSON.stringify({ settings }) });
      document.getElementById("settings-saved-msg").textContent = "Settings saved.";
      toast("Settings updated");
      setTimeout(() => { document.getElementById("settings-saved-msg").textContent = ""; }, 2500);
      loadOverview();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Chart crosshair interaction
  const priceCanvas = document.getElementById("price-chart");
  priceCanvas.addEventListener("mousemove", (e) => {
    const s = state.currentAnalysis?.technical?.series;
    if (!s || !s.dates.length) return;
    const rect = priceCanvas.getBoundingClientRect();
    const padL = 10, padR = 62;
    const plotW = Math.max(1, rect.width - padL - padR);
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left - padL) / plotW));
    const idx = Math.round(ratio * (s.dates.length - 1));
    if (idx !== state.hoverIdx) {
      state.hoverIdx = idx;
      drawPriceChart();
      drawRsiChart();
      drawMacdChart();
      updateHoverReadout(idx);
    }
  });
  priceCanvas.addEventListener("mouseleave", () => {
    state.hoverIdx = null;
    document.getElementById("an-hover-readout").textContent = "";
    if (state.currentAnalysis) {
      drawPriceChart();
      drawRsiChart();
      drawMacdChart();
    }
  });

  window.addEventListener("resize", () => {
    if (state.view === "analysis" && state.currentAnalysis) drawAllAnalysisCharts();
    if (state.view === "portfolio" && state.overview) drawEquityChart();
    if (state.view === "backtest" && state.currentBacktest) drawBacktestChart();
  });
}

// ---------------- Data Loading ----------------
async function loadOverview() {
  try {
    const data = await api("/api/overview");
    state.overview = data;
    renderHeader(data.status);
    renderMacro(data.macro);
    renderKPIs(data.portfolio);
    renderScanner();
    renderPortfolio(data.portfolio, data.logs);
    populateSettings(data.status.settings);
  } catch (err) {
    console.error("Overview error:", err);
  }
}

async function loadAnalysis(symbol) {
  const sym = symbol.toUpperCase().trim();
  const period = document.getElementById("analyze-period").value;
  const interval = document.getElementById("analyze-interval").value;
  document.getElementById("analyze-symbol-input").value = sym;
  document.getElementById("an-title").textContent = `Loading ${sym}…`;
  try {
    const data = await api(`/api/analyze/${encodeURIComponent(sym)}?period=${period}&interval=${interval}`);
    state.currentAnalysis = data;
    state.hoverIdx = null;
    renderAnalysis(data);
  } catch (err) {
    toast(err.message, "err");
  }
}

// ---------------- Renderers ----------------
function renderHeader(status) {
  const chip = document.getElementById("bot-status-indicator");
  const lbl = document.getElementById("bot-status-label");
  const btn = document.getElementById("btn-bot-toggle");
  if (status.scanning) {
    chip.className = "status-chip status-scanning";
    lbl.textContent = "Scanning…";
  } else if (status.running) {
    chip.className = "status-chip status-active";
    lbl.textContent = "Loop Active";
  } else {
    chip.className = "status-chip";
    lbl.textContent = "Paused";
  }
  btn.textContent = status.running ? "Pause" : "Resume";
  document.getElementById("auto-trade-toggle").checked = Boolean(status.auto_trade_enabled);
  document.getElementById("last-scan-time").textContent = status.last_scan_at
    ? `Scanned ${status.last_scan_at}`
    : "Initial scan running…";
  document.getElementById("footer-scan-count").textContent = `Scans: ${status.scan_count}`;
}

function renderMacro(macro) {
  if (!macro) return;
  const regEl = document.getElementById("macro-regime-text");
  regEl.textContent = `${macro.regime || "Neutral"} (${fmtSigned(macro.score)})`;
  regEl.className = macro.score >= 20 ? "bull" : (macro.score <= -20 ? "bear" : "neutral");

  const badge = document.getElementById("data-source-badge");
  const src = macro.source || "simulated";
  badge.textContent = src === "live" ? "Live Feed" : "Simulated Feed";
  badge.className = `source-badge ${src}`;

  const strip = document.getElementById("macro-metrics-strip");
  const m = macro.metrics || {};
  const items = [
    { key: "sp500", label: "S&P 500" },
    { key: "vix", label: "VIX" },
    { key: "us10y", label: "US 10Y", usePct: true },
    { key: "dxy", label: "DXY" },
  ];
  let html = "";
  for (const it of items) {
    const obj = m[it.key];
    if (!obj) continue;
    const val = it.usePct && obj.normalized_pct !== undefined
      ? `${obj.normalized_pct.toFixed(2)}%`
      : fmtPrice(obj.value);
    const chg = obj.change_1d_pct;
    html += `<div class="macro-item">
      <span class="m-lbl">${it.label}</span>
      <span class="m-val">${val}</span>
      <span class="m-chg ${clsSign(chg)}">${fmtSigned(chg, "%")}</span>
    </div>`;
  }
  if (macro.yield_spread_10y_3m !== null && macro.yield_spread_10y_3m !== undefined) {
    const ys = macro.yield_spread_10y_3m;
    html += `<div class="macro-item">
      <span class="m-lbl">10Y-3M</span>
      <span class="m-val ${clsSign(ys)}">${fmtSigned(ys, "%")}</span>
    </div>`;
  }
  strip.innerHTML = html;
}

function renderKPIs(p) {
  document.getElementById("kpi-equity").textContent = fmtMoney(p.equity);
  document.getElementById("kpi-equity-sub").textContent = `Cash: ${fmtMoney(p.cash)}`;

  const tp = document.getElementById("kpi-total-pnl");
  tp.textContent = (p.total_pnl >= 0 ? "+" : "") + fmtMoney(p.total_pnl);
  tp.className = `kpi-value mono ${clsSign(p.total_pnl)}`;
  document.getElementById("kpi-total-pnl-pct").textContent = fmtSigned(p.total_pnl_pct, "%");

  const dp = document.getElementById("kpi-daily-pnl");
  dp.textContent = (p.daily_pnl >= 0 ? "+" : "") + fmtMoney(p.daily_pnl);
  dp.className = `kpi-value mono ${clsSign(p.daily_pnl)}`;
  document.getElementById("kpi-daily-pnl-pct").textContent = fmtSigned(p.daily_pnl_pct, "%");

  document.getElementById("kpi-positions").textContent = String(p.positions.length);
  document.getElementById("kpi-invested").textContent = `Invested: ${fmtMoney(p.invested)}`;

  document.getElementById("kpi-winrate").textContent = `${p.win_rate_pct.toFixed(1)}%`;
  document.getElementById("kpi-pf").textContent = `PF: ${p.profit_factor.toFixed(2)} · DD: ${p.drawdown_pct.toFixed(1)}%`;
}

function scoreMiniHtml(score) {
  const s = Number(score || 0);
  const pct = Math.min(100, Math.abs(s));
  const color = s >= 15 ? "var(--bull)" : (s <= -15 ? "var(--bear)" : "var(--neutral)");
  return `<div class="score-bar-inline">
    <div class="mini-track"><div class="mini-fill" style="width:${pct}%;background:${color}"></div></div>
    <span class="${clsSign(s)}">${fmtSigned(s)}</span>
  </div>`;
}

function renderScanner() {
  const tbody = document.getElementById("scanner-tbody");
  const all = state.overview?.signals || [];
  const rows = state.assetFilter === "all" ? all : all.filter((r) => r.asset_class === state.assetFilter);
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="13" class="empty-cell">${all.length ? "No assets in this filter" : "Scanning watchlist… please wait a few seconds"}</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((r) => {
    const plan = r.trade_plan || {};
    return `<tr>
      <td><div class="sym-cell"><strong>${escapeHtml(r.symbol)}</strong><span>${escapeHtml(r.name)}</span></div></td>
      <td><span class="tag">${escapeHtml(r.asset_class)}</span></td>
      <td class="num">${fmtPrice(r.price)}</td>
      <td class="num ${clsSign(r.change_1d_pct)}">${fmtSigned(r.change_1d_pct, "%")}</td>
      <td class="num">${scoreMiniHtml(r.ta_score)}</td>
      <td class="num">${scoreMiniHtml(r.fa_score)}</td>
      <td class="num"><strong class="${clsSign(r.composite_score)}">${fmtSigned(r.composite_score)}</strong></td>
      <td><span class="action-badge ${actionClass(r.action)}">${escapeHtml(r.action)}</span></td>
      <td class="num">${Number(r.confidence || 0).toFixed(0)}%</td>
      <td class="num ${r.rsi14 < 30 ? "bull" : (r.rsi14 > 70 ? "bear" : "")}">${r.rsi14 ?? "—"}</td>
      <td class="num bear">${fmtPrice(plan.stop_loss)}</td>
      <td class="num bull">${fmtPrice(plan.take_profit_1)}</td>
      <td>
        <div class="inline-form">
          <button class="btn btn-secondary btn-sm" onclick="openAnalysis('${escapeHtml(r.symbol)}')">Analyze</button>
          <button class="btn btn-ghost btn-sm" title="Remove" onclick="removeTicker('${escapeHtml(r.symbol)}')">×</button>
        </div>
      </td>
    </tr>`;
  }).join("");
}

window.openAnalysis = function (sym) {
  switchView("analysis");
  loadAnalysis(sym);
};

window.removeTicker = async function (sym) {
  try {
    await api(`/api/watchlist/${encodeURIComponent(sym)}`, { method: "DELETE" });
    toast(`Removed ${sym}`);
    loadOverview();
  } catch (err) {
    toast(err.message, "err");
  }
};

window.closePosition = async function (sym) {
  try {
    const res = await api(`/api/positions/${encodeURIComponent(sym)}/close`, { method: "POST" });
    toast(`Closed ${sym} | P&L ${fmtMoney(res.execution.pnl)}`);
    loadOverview();
  } catch (err) {
    toast(err.message, "err");
  }
};

function renderPillarBar(label, score) {
  const s = Math.max(-100, Math.min(100, Number(score || 0)));
  const half = Math.abs(s) / 2;
  const left = s >= 0 ? 50 : 50 - half;
  const color = s >= 15 ? "var(--bull)" : (s <= -15 ? "var(--bear)" : "var(--neutral)");
  return `<div class="pillar-bar-row">
    <span class="muted">${escapeHtml(label)}</span>
    <div class="pillar-bar-track"><div class="pillar-bar-fill" style="left:${left}%;width:${half}%;background:${color}"></div></div>
    <span class="num ${clsSign(s)}">${fmtSigned(s)}</span>
  </div>`;
}

function renderAnalysis(d) {
  const ind = d.technical.indicators || {};
  const sig = d.signal;
  const plan = sig.trade_plan;

  document.getElementById("an-title").textContent = `${d.symbol} — ${d.name}`;
  document.getElementById("an-price").textContent = fmtMoney(ind.price);
  const chgEl = document.getElementById("an-change");
  chgEl.textContent = fmtSigned(ind.change_1d_pct, "%");
  chgEl.className = `mono ${clsSign(ind.change_1d_pct)}`;
  document.getElementById("an-class-badge").textContent = d.asset_class;

  const srcBadge = document.getElementById("an-source-badge");
  srcBadge.textContent = d.data_source === "live" ? "Live Data" : "Simulated Data";
  srcBadge.className = `source-badge ${d.data_source}`;

  const actEl = document.getElementById("an-action-badge");
  actEl.textContent = sig.action;
  actEl.className = `action-hero ${sig.action.includes("BUY") ? "bull" : (sig.action.includes("SELL") ? "bear" : "neutral")}`;
  const scEl = document.getElementById("an-composite-score");
  scEl.textContent = fmtSigned(sig.composite_score);
  scEl.className = `score-big mono ${clsSign(sig.composite_score)}`;
  document.getElementById("an-confidence").textContent = `Conf: ${sig.confidence.toFixed(0)}%`;

  document.getElementById("an-pillar-summary").innerHTML = [
    renderPillarBar(`Technical (${Math.round(sig.weights.technical * 100)}%)`, sig.scores.technical),
    renderPillarBar(`Fundamental (${Math.round(sig.weights.fundamental * 100)}%)`, sig.scores.fundamental),
    renderPillarBar(`Macro (${Math.round(sig.weights.macro * 100)}%)`, sig.scores.macro),
  ].join("");

  document.getElementById("tp-entry").textContent = fmtPrice(plan.entry);
  document.getElementById("tp-sl").textContent = fmtPrice(plan.stop_loss);
  document.getElementById("tp-tp1").textContent = fmtPrice(plan.take_profit_1);
  document.getElementById("tp-tp2").textContent = fmtPrice(plan.take_profit_2);
  document.getElementById("tp-qty").textContent = String(plan.suggested_qty);
  document.getElementById("tp-risk").textContent = fmtMoney(plan.max_risk_usd);
  document.getElementById("order-notional-input").placeholder = `Default ~${fmtMoney(plan.suggested_notional_usd, 0)}`;

  document.getElementById("an-rationale-list").innerHTML = (sig.rationale || [])
    .map((r) => `<li>${escapeHtml(r)}</li>`).join("");

  // Sub-tab TA
  const sub = d.technical.sub_scores || {};
  document.getElementById("subtab-ta").innerHTML = `
    <div style="margin-bottom:14px;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;">
      ${renderPillarBar("Trend", sub.trend)}
      ${renderPillarBar("Momentum", sub.momentum)}
      ${renderPillarBar("Volatility", sub.volatility)}
      ${renderPillarBar("Volume", sub.volume)}
      ${renderPillarBar("Structure", sub.structure)}
    </div>
    <div class="metrics-groups">
      <div class="metric-group"><h3>Trend Indicators</h3>
        ${kv("SMA 20 / 50 / 200", `${fmtPrice(ind.sma20)} / ${fmtPrice(ind.sma50)} / ${fmtPrice(ind.sma200)}`)}
        ${kv("EMA 9 / 21 / 55", `${fmtPrice(ind.ema9)} / ${fmtPrice(ind.ema21)} / ${fmtPrice(ind.ema55)}`)}
        ${kv("Golden / Death Cross", ind.cross_status)}
        ${kv("ADX (14) / +DI / -DI", `${ind.adx14} / ${ind.plus_di} / ${ind.minus_di}`)}
        ${kv("Supertrend", `${fmtPrice(ind.supertrend)} (${ind.supertrend_dir})`)}
        ${kv("Parabolic SAR", `${fmtPrice(ind.parabolic_sar)} (${ind.sar_dir})`)}
        ${kv("Ichimoku Tenkan / Kijun", `${fmtPrice(ind.ichimoku_tenkan)} / ${fmtPrice(ind.ichimoku_kijun)}`)}
        ${kv("LinReg Slope (20D)", `${ind.linreg_slope_pct}% / bar`)}
      </div>
      <div class="metric-group"><h3>Momentum Oscillators</h3>
        ${kv("RSI (14) / RSI (7)", `${ind.rsi14} / ${ind.rsi7}`)}
        ${kv("MACD / Signal", `${ind.macd} / ${ind.macd_signal}`)}
        ${kv("MACD Histogram", ind.macd_hist)}
        ${kv("Stochastic %K / %D", `${ind.stoch_k} / ${ind.stoch_d}`)}
        ${kv("Stochastic RSI", ind.stoch_rsi)}
        ${kv("Williams %R (14)", ind.williams_r)}
        ${kv("CCI (20)", ind.cci20)}
        ${kv("ROC 12D / 24D", `${ind.roc12}% / ${ind.roc24}%`)}
        ${kv("MFI (14)", ind.mfi14 ?? "N/A")}
      </div>
      <div class="metric-group"><h3>Volatility &amp; Risk</h3>
        ${kv("ATR (14)", `${fmtPrice(ind.atr14)} (${ind.atr_pct}%)`)}
        ${kv("BB Upper / Mid / Lower", `${fmtPrice(ind.bb_upper)} / ${fmtPrice(ind.bb_mid)} / ${fmtPrice(ind.bb_lower)}`)}
        ${kv("BB Width / %B", `${ind.bb_width_pct}% / ${ind.bb_pct_b}`)}
        ${kv("Keltner Upper / Lower", `${fmtPrice(ind.kc_upper)} / ${fmtPrice(ind.kc_lower)}`)}
        ${kv("TTM Squeeze", ind.ttm_squeeze ? "ACTIVE (Breakout setup)" : "Off")}
        ${kv("Hist. Vol 20D / 60D", `${ind.hv20_pct}% / ${ind.hv60_pct}%`)}
      </div>
      <div class="metric-group"><h3>Volume &amp; Flow</h3>
        ${kv("OBV Trend", ind.obv_trend)}
        ${kv("Rolling VWAP (20)", fmtPrice(ind.vwap20))}
        ${kv("Chaikin Money Flow (20)", ind.cmf20 ?? "N/A")}
        ${kv("A/D Line Regime", ind.ad_trend)}
        ${kv("Volume Ratio (vs 20D avg)", ind.volume_ratio !== null ? `${ind.volume_ratio}x` : "N/A")}
        ${kv("Donchian 20 High / Low", `${fmtPrice(ind.donchian_high20)} / ${fmtPrice(ind.donchian_low20)}`)}
      </div>
    </div>`;

  // Sub-tab FA
  const fa = d.fundamental;
  const fSub = fa.sub_scores || {};
  const metricGroupsHtml = Object.entries(fa.metrics || {}).map(([groupName, items]) => `
    <div class="metric-group"><h3>${escapeHtml(groupName)}</h3>
      ${items.map((it) => kv(it.label, it.value)).join("")}
    </div>`).join("");
  document.getElementById("subtab-fa").innerHTML = `
    <div style="margin-bottom:14px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
      <div><strong>${escapeHtml(fa.rating)}</strong> · <span class="muted">${escapeHtml(fa.sector)} / ${escapeHtml(fa.industry)}</span></div>
      <span class="source-badge ${d.fundamental_source}">${d.fundamental_source === "live" ? "Live Fundamentals" : "Simulated Fundamentals"}</span>
    </div>
    <div style="margin-bottom:14px;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;">
      ${renderPillarBar("Valuation", fSub.valuation)}
      ${renderPillarBar("Profitability", fSub.profitability)}
      ${renderPillarBar("Growth", fSub.growth)}
      ${renderPillarBar("Health", fSub.health)}
      ${renderPillarBar("Sentiment", fSub.sentiment)}
    </div>
    <div class="metrics-groups">${metricGroupsHtml}</div>`;

  // Sub-tab Levels, Patterns & Sentiment
  const lv = d.technical.levels || {};
  const pv = lv.pivots || {};
  const fib = lv.fibonacci || {};
  const pats = d.technical.patterns || [];
  const div = d.technical.divergence;
  const sent = fa.news_sentiment || { items: [] };
  document.getElementById("subtab-levels").innerHTML = `
    <div class="metrics-groups">
      <div class="metric-group"><h3>Classic Pivot Points</h3>
        ${kv("Resistance 3 (R3)", fmtPrice(pv.r3))}
        ${kv("Resistance 2 (R2)", fmtPrice(pv.r2))}
        ${kv("Resistance 1 (R1)", fmtPrice(pv.r1))}
        ${kv("Pivot Point (PP)", fmtPrice(pv.pp))}
        ${kv("Support 1 (S1)", fmtPrice(pv.s1))}
        ${kv("Support 2 (S2)", fmtPrice(pv.s2))}
        ${kv("Support 3 (S3)", fmtPrice(pv.s3))}
      </div>
      <div class="metric-group"><h3>Fibonacci Retracement</h3>
        ${Object.entries(fib).map(([k, v]) => kv(k, fmtPrice(v))).join("")}
        ${kv("Range Position", `${lv.range_position_pct ?? "—"}%`)}
      </div>
      <div class="metric-group"><h3>Patterns &amp; Divergences</h3>
        ${div ? kv("RSI Divergence", `${div.type} (${div.bias})`) : kv("RSI Divergence", "None detected")}
        ${pats.length ? pats.map((p) => kv(p.name, `${p.bias.toUpperCase()} — ${p.note}`)).join("") : `<div class="muted" style="padding:8px 0;">No major candlestick reversal pattern on the latest bar.</div>`}
      </div>
    </div>
    <div style="margin-top:16px;">
      <h3 style="margin:0 0 10px;font-size:12px;text-transform:uppercase;letter-spacing:0.06em;color:var(--text-muted);">News Sentiment — ${escapeHtml(sent.label || "Neutral")} (${fmtSigned(sent.score)})</h3>
      <div class="news-list">
        ${(sent.items || []).length
          ? sent.items.map((n) => `<div class="news-item">
              <div><a href="${escapeHtml(n.link || "#")}" target="_blank" rel="noopener">${escapeHtml(n.title)}</a><div class="muted" style="font-size:11px;margin-top:2px;">${escapeHtml(n.publisher)} · ${escapeHtml(n.published)}</div></div>
              <span class="action-badge ${n.sentiment === "bullish" ? "action-buy" : (n.sentiment === "bearish" ? "action-sell" : "action-hold")}">${escapeHtml(n.sentiment)}</span>
            </div>`).join("")
          : `<div class="muted">No live headlines returned for this symbol.</div>`}
      </div>
    </div>`;

  document.getElementById("sub-rsi-val").textContent = ind.rsi14 ?? "—";
  document.getElementById("sub-macd-val").textContent = `${ind.macd ?? "—"} / ${ind.macd_signal ?? "—"}`;
  requestAnimationFrame(drawAllAnalysisCharts);
}

function kv(k, v) {
  return `<div class="kv-row"><span>${escapeHtml(k)}</span><strong>${escapeHtml(v ?? "—")}</strong></div>`;
}

function renderPortfolio(p, logs) {
  const posBody = document.getElementById("positions-tbody");
  if (!p.positions.length) {
    posBody.innerHTML = `<tr><td colspan="10" class="empty-cell">No open positions</td></tr>`;
  } else {
    posBody.innerHTML = p.positions.map((pos) => `<tr>
      <td><strong class="mono">${escapeHtml(pos.symbol)}</strong></td>
      <td><span class="tag">${escapeHtml(pos.asset_class)}</span></td>
      <td class="num">${pos.quantity}</td>
      <td class="num">${fmtPrice(pos.entry_price)}</td>
      <td class="num">${fmtPrice(pos.current_price)}</td>
      <td class="num">${fmtMoney(pos.market_value)}</td>
      <td class="num ${clsSign(pos.unrealized_pnl)}">${fmtMoney(pos.unrealized_pnl)} (${fmtSigned(pos.unrealized_pnl_pct, "%")})</td>
      <td class="num bear">${pos.stop_loss ? fmtPrice(pos.stop_loss) : "—"}</td>
      <td class="num bull">${pos.take_profit ? fmtPrice(pos.take_profit) : "—"}</td>
      <td><button class="btn btn-bear btn-sm" onclick="closePosition('${escapeHtml(pos.symbol)}')">Close</button></td>
    </tr>`).join("");
  }

  const trBody = document.getElementById("trades-tbody");
  if (!p.trades.length) {
    trBody.innerHTML = `<tr><td colspan="9" class="empty-cell">No trades executed yet</td></tr>`;
  } else {
    trBody.innerHTML = p.trades.map((t) => `<tr>
      <td class="mono muted">${escapeHtml(t.timestamp)}</td>
      <td><strong class="mono">${escapeHtml(t.symbol)}</strong></td>
      <td><span class="action-badge ${t.side === "BUY" ? "action-buy" : "action-sell"}">${escapeHtml(t.side)}</span></td>
      <td class="num">${t.quantity}</td>
      <td class="num">${fmtPrice(t.price)}</td>
      <td class="num">${fmtMoney(t.gross_value)}</td>
      <td class="num muted">${fmtMoney(t.commission)}</td>
      <td class="num ${clsSign(t.pnl)}">${t.pnl !== null ? `${fmtMoney(t.pnl)} (${fmtSigned(t.pnl_pct, "%")})` : "—"}</td>
      <td class="muted">${escapeHtml(t.reason)}</td>
    </tr>`).join("");
  }

  const logEl = document.getElementById("activity-log");
  logEl.innerHTML = (logs || []).map((l) => `<div class="log-entry">
    <span class="muted">${escapeHtml((l.timestamp || "").slice(11))}</span>
    <span class="log-lvl ${escapeHtml(l.level)}">${escapeHtml(l.level)}</span>
    <span>${escapeHtml(l.message)}</span>
  </div>`).join("");

  if (state.view === "portfolio") requestAnimationFrame(drawEquityChart);
}

function renderBacktest(res) {
  document.getElementById("bt-results").classList.remove("hidden");
  const m = res.metrics;
  document.getElementById("bt-chart-title").textContent = `${res.symbol} (${res.strategy.replace("_", " ")}) — ${res.start_date} to ${res.end_date}`;
  document.getElementById("bt-kpis").innerHTML = [
    ["Total Return", fmtSigned(m.total_return_pct, "%"), clsSign(m.total_return_pct), `Final: ${fmtMoney(m.final_equity)}`],
    ["Buy & Hold", fmtSigned(m.buy_hold_return_pct, "%"), clsSign(m.buy_hold_return_pct), `Alpha: ${fmtSigned(m.alpha_pct, "%")}`],
    ["Sharpe / Sortino", `${m.sharpe_ratio.toFixed(2)}`, m.sharpe_ratio >= 1 ? "bull" : "", `Sortino: ${m.sortino_ratio.toFixed(2)}`],
    ["Max Drawdown", `${m.max_drawdown_pct.toFixed(2)}%`, "bear", `Bars: ${res.bars_tested}`],
    ["Win Rate / PF", `${m.win_rate_pct.toFixed(1)}%`, "", `PF: ${m.profit_factor.toFixed(2)} · ${m.total_trades} trades`],
  ].map(([lbl, val, cls, sub]) => `<div class="kpi-box">
      <span class="kpi-label">${lbl}</span>
      <span class="kpi-value mono ${cls}">${val}</span>
      <span class="kpi-sub mono">${sub}</span>
    </div>`).join("");

  document.getElementById("bt-trades-tbody").innerHTML = res.trades.length
    ? res.trades.map((t) => `<tr>
        <td class="mono">${escapeHtml(t.entry_date)}</td>
        <td class="mono">${escapeHtml(t.exit_date)}</td>
        <td class="num">${fmtPrice(t.entry_price)}</td>
        <td class="num">${fmtPrice(t.exit_price)}</td>
        <td class="num">${t.quantity}</td>
        <td class="num ${clsSign(t.pnl)}">${fmtMoney(t.pnl)}</td>
        <td class="num ${clsSign(t.pnl_pct)}">${fmtSigned(t.pnl_pct, "%")}</td>
        <td class="muted">${escapeHtml(t.reason)}</td>
      </tr>`).join("")
    : `<tr><td colspan="8" class="empty-cell">No trades triggered with current parameters</td></tr>`;

  requestAnimationFrame(drawBacktestChart);
}

function populateSettings(settings) {
  if (!settings) return;
  const form = document.getElementById("settings-form");
  // Skip overwriting while user is actively editing
  if (form.contains(document.activeElement)) return;
  Object.entries(settings).forEach(([k, v]) => {
    const el = form.querySelector(`[name="${k}"]`);
    if (!el) return;
    if (el.type === "checkbox") el.checked = Boolean(v);
    else el.value = v;
  });
}

// ---------------- High-DPI Canvas Charts ----------------
function setupCanvas(id) {
  const canvas = document.getElementById(id);
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(200, Math.floor(rect.width));
  const h = Math.max(80, Math.floor(rect.height));
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function drawAllAnalysisCharts() {
  drawPriceChart();
  drawRsiChart();
  drawMacdChart();
}

function updateHoverReadout(i) {
  const s = state.currentAnalysis?.technical?.series;
  if (!s || i < 0 || i >= s.dates.length) return;
  document.getElementById("an-hover-readout").textContent =
    `${s.dates[i]}  O:${fmtPrice(s.open[i])}  H:${fmtPrice(s.high[i])}  L:${fmtPrice(s.low[i])}  C:${fmtPrice(s.close[i])}`;
}

function drawLineOverlay(ctx, arr, xAt, yAt, color, width = 1.4, dash = []) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dash);
  ctx.beginPath();
  let started = false;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v === null || v === undefined) continue;
    const x = xAt(i), y = yAt(v);
    if (!started) { ctx.moveTo(x, y); started = true; }
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.restore();
}

function drawPriceChart() {
  const s = state.currentAnalysis?.technical?.series;
  if (!s || !s.close?.length) return;
  const { ctx, w, h } = setupCanvas("price-chart");
  const padL = 10, padR = 62, padT = 12, padB = 22;
  const plotW = w - padL - padR;
  const volH = 52;
  const plotH = h - padT - padB - volH;
  const n = s.close.length;

  let minP = Math.min(...s.low.filter((v) => v !== null));
  let maxP = Math.max(...s.high.filter((v) => v !== null));
  const extra = [];
  if (state.overlays.bb) extra.push(...s.bb_upper, ...s.bb_lower);
  if (state.overlays.sma200) extra.push(...s.sma200);
  extra.filter((v) => v !== null && v !== undefined).forEach((v) => {
    if (v < minP) minP = v;
    if (v > maxP) maxP = v;
  });
  const padP = (maxP - minP) * 0.06 || 1;
  minP -= padP; maxP += padP;

  const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
  const yAt = (p) => padT + ((maxP - p) / (maxP - minP)) * plotH;

  // Grid & right axis labels
  ctx.strokeStyle = "rgba(255,255,255,0.05)";
  ctx.fillStyle = "#657282";
  ctx.font = "10.5px JetBrains Mono, monospace";
  ctx.textAlign = "left";
  for (let g = 0; g <= 4; g++) {
    const p = maxP - (g / 4) * (maxP - minP);
    const y = yAt(p);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    ctx.fillText(fmtPrice(p), w - padR + 6, y + 3);
  }

  // Support & Resistance levels
  if (state.overlays.levels) {
    const lv = state.currentAnalysis.technical.levels || {};
    (lv.supports || []).forEach((p) => {
      if (p < minP || p > maxP) return;
      const y = yAt(p);
      ctx.save(); ctx.strokeStyle = "rgba(16,185,129,0.38)"; ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke(); ctx.restore();
    });
    (lv.resistances || []).forEach((p) => {
      if (p < minP || p > maxP) return;
      const y = yAt(p);
      ctx.save(); ctx.strokeStyle = "rgba(239,68,68,0.38)"; ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke(); ctx.restore();
    });
  }

  // Volume bars
  const maxV = Math.max(...s.volume, 1);
  const barW = Math.max(1.5, Math.min(8, (plotW / n) * 0.68));
  const volTop = padT + plotH + 8;
  for (let i = 0; i < n; i++) {
    const x = xAt(i);
    const bh = (s.volume[i] / maxV) * (volH - 10);
    ctx.fillStyle = s.close[i] >= s.open[i] ? "rgba(16,185,129,0.28)" : "rgba(239,68,68,0.28)";
    ctx.fillRect(x - barW / 2, volTop + (volH - 10 - bh), barW, bh);
  }

  // Candlesticks
  for (let i = 0; i < n; i++) {
    const x = xAt(i);
    const o = s.open[i], hi = s.high[i], lo = s.low[i], c = s.close[i];
    const up = c >= o;
    const color = up ? "#10b981" : "#ef4444";
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, yAt(hi));
    ctx.lineTo(x, yAt(lo));
    ctx.stroke();
    const yTop = yAt(Math.max(o, c));
    const yBot = yAt(Math.min(o, c));
    ctx.fillRect(x - barW / 2, yTop, barW, Math.max(1.2, yBot - yTop));
  }

  // Overlays
  if (state.overlays.bb) {
    drawLineOverlay(ctx, s.bb_upper, xAt, yAt, "rgba(148,163,184,0.55)", 1.1, [3, 3]);
    drawLineOverlay(ctx, s.bb_lower, xAt, yAt, "rgba(148,163,184,0.55)", 1.1, [3, 3]);
  }
  if (state.overlays.sma20) drawLineOverlay(ctx, s.sma20, xAt, yAt, "#3b82f6", 1.3);
  if (state.overlays.sma50) drawLineOverlay(ctx, s.sma50, xAt, yAt, "#f59e0b", 1.4);
  if (state.overlays.sma200) drawLineOverlay(ctx, s.sma200, xAt, yAt, "#cbd5e1", 1.5);
  if (state.overlays.supertrend) {
    for (let i = 1; i < n; i++) {
      if (s.supertrend[i] === null || s.supertrend[i - 1] === null) continue;
      ctx.strokeStyle = s.supertrend_dir[i] === 1 ? "#10b981" : "#ef4444";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(xAt(i - 1), yAt(s.supertrend[i - 1]));
      ctx.lineTo(xAt(i), yAt(s.supertrend[i]));
      ctx.stroke();
    }
  }

  // Date ticks
  ctx.fillStyle = "#657282";
  const step = Math.max(1, Math.floor(n / 6));
  for (let i = 0; i < n; i += step) {
    const tx = xAt(i);
    ctx.textAlign = i === 0 ? "left" : (tx > w - padR - 40 ? "right" : "center");
    ctx.fillText(String(s.dates[i]).slice(0, 10), i === 0 ? padL : tx, h - 5);
  }

  // Crosshair
  if (state.hoverIdx !== null && state.hoverIdx < n) {
    const cx = xAt(state.hoverIdx);
    ctx.save(); ctx.strokeStyle = "rgba(255,255,255,0.28)"; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, h - padB); ctx.stroke(); ctx.restore();
  }
}

function drawRsiChart() {
  const s = state.currentAnalysis?.technical?.series;
  if (!s || !s.rsi14?.length) return;
  const { ctx, w, h } = setupCanvas("rsi-chart");
  const padL = 10, padR = 62, padT = 8, padB = 8;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const n = s.rsi14.length;
  const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
  const yAt = (v) => padT + ((100 - v) / 100) * plotH;

  // 30/70 guides
  ctx.fillStyle = "rgba(59,130,246,0.06)";
  ctx.fillRect(padL, yAt(70), plotW, yAt(30) - yAt(70));
  ctx.font = "10px JetBrains Mono, monospace";
  ctx.fillStyle = "#657282";
  [70, 50, 30].forEach((lvl) => {
    const y = yAt(lvl);
    ctx.strokeStyle = lvl === 50 ? "rgba(255,255,255,0.06)" : "rgba(255,255,255,0.12)";
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    ctx.fillText(String(lvl), w - padR + 6, y + 3);
  });
  drawLineOverlay(ctx, s.rsi14, xAt, yAt, "#3b82f6", 1.5);
  if (state.hoverIdx !== null && state.hoverIdx < n) {
    const cx = xAt(state.hoverIdx);
    ctx.save(); ctx.strokeStyle = "rgba(255,255,255,0.28)"; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, h - padB); ctx.stroke(); ctx.restore();
  }
}

function drawMacdChart() {
  const s = state.currentAnalysis?.technical?.series;
  if (!s || !s.macd?.length) return;
  const { ctx, w, h } = setupCanvas("macd-chart");
  const padL = 10, padR = 62, padT = 8, padB = 8;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const n = s.macd.length;
  const all = [...s.macd, ...s.macd_signal, ...s.macd_hist].filter((v) => v !== null && v !== undefined);
  const absMax = Math.max(...all.map((v) => Math.abs(v)), 1e-6) * 1.15;
  const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
  const yAt = (v) => padT + ((absMax - v) / (2 * absMax)) * plotH;

  ctx.strokeStyle = "rgba(255,255,255,0.12)";
  ctx.beginPath(); ctx.moveTo(padL, yAt(0)); ctx.lineTo(w - padR, yAt(0)); ctx.stroke();

  const barW = Math.max(1.5, Math.min(6, (plotW / n) * 0.65));
  for (let i = 0; i < n; i++) {
    const v = s.macd_hist[i];
    if (v === null || v === undefined) continue;
    ctx.fillStyle = v >= 0 ? "rgba(16,185,129,0.5)" : "rgba(239,68,68,0.5)";
    const y0 = yAt(0), y1 = yAt(v);
    ctx.fillRect(xAt(i) - barW / 2, Math.min(y0, y1), barW, Math.max(1, Math.abs(y1 - y0)));
  }
  drawLineOverlay(ctx, s.macd, xAt, yAt, "#3b82f6", 1.3);
  drawLineOverlay(ctx, s.macd_signal, xAt, yAt, "#f59e0b", 1.2);
}

function drawDualCurveChart(canvasId, seriesA, seriesB, labelDates, colorA, colorB) {
  if (!seriesA?.length) return;
  const { ctx, w, h } = setupCanvas(canvasId);
  const padL = 12, padR = 68, padT = 16, padB = 22;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const combined = [...seriesA, ...(seriesB || [])].filter((v) => v !== null && v !== undefined);
  let minV = Math.min(...combined);
  let maxV = Math.max(...combined);
  const pad = (maxV - minV) * 0.08 || Math.max(100, minV * 0.02);
  minV -= pad; maxV += pad;

  const n = seriesA.length;
  const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
  const yAt = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;

  ctx.strokeStyle = "rgba(255,255,255,0.06)";
  ctx.fillStyle = "#657282";
  ctx.font = "10.5px JetBrains Mono, monospace";
  ctx.textAlign = "left";
  for (let g = 0; g <= 4; g++) {
    const v = maxV - (g / 4) * (maxV - minV);
    const y = yAt(v);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    ctx.fillText(fmtMoney(v, 0), w - padR + 6, y + 3);
  }
  if (seriesB?.length) drawLineOverlay(ctx, seriesB, xAt, yAt, colorB, 1.6, [4, 3]);
  drawLineOverlay(ctx, seriesA, xAt, yAt, colorA, 2.2);

  // Subtle fill under primary curve
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(xAt(0), yAt(seriesA[0]));
  for (let i = 1; i < n; i++) ctx.lineTo(xAt(i), yAt(seriesA[i]));
  ctx.lineTo(xAt(n - 1), h - padB);
  ctx.lineTo(xAt(0), h - padB);
  ctx.closePath();
  ctx.fillStyle = "rgba(16,185,129,0.08)";
  ctx.fill();
  ctx.restore();

  ctx.fillStyle = "#657282";
  const step = Math.max(1, Math.floor(n / 5));
  for (let i = 0; i < n; i += step) {
    const tx = xAt(i);
    ctx.textAlign = i === 0 ? "left" : (tx > w - padR - 40 ? "right" : "center");
    ctx.fillText(String(labelDates[i] || "").slice(0, 10), i === 0 ? padL : tx, h - 5);
  }
}

function drawEquityChart() {
  const curve = state.overview?.portfolio?.equity_curve || [];
  if (!curve.length) return;
  drawDualCurveChart(
    "equity-chart",
    curve.map((c) => c.equity),
    null,
    curve.map((c) => c.timestamp),
    "#10b981",
    "#3b82f6"
  );
}

function drawBacktestChart() {
  const curve = state.currentBacktest?.equity_curve || [];
  if (!curve.length) return;
  drawDualCurveChart(
    "bt-chart",
    curve.map((c) => c.equity),
    curve.map((c) => c.buy_hold),
    curve.map((c) => c.date),
    "#10b981",
    "#3b82f6"
  );
}

// ---------------- Boot ----------------
document.addEventListener("DOMContentLoaded", () => {
  initEvents();
  loadOverview();
  state.refreshTimer = setInterval(loadOverview, 12000);
});
