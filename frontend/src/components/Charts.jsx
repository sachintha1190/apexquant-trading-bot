import { useEffect, useRef } from 'react';
import { fmtMoney, fmtPrice } from '../api';

function useCanvasSize(ref, deps = []) {
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return undefined;
    const ro = new ResizeObserver(() => {
      canvas.dispatchEvent(new Event('canvas-resize'));
    });
    if (canvas.parentElement) ro.observe(canvas.parentElement);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

function prepCanvas(canvas) {
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(200, Math.floor(rect.width));
  const h = Math.max(80, Math.floor(rect.height));
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function strokeLine(ctx, arr, xAt, yAt, color, width = 1.3, dash = []) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dash);
  ctx.beginPath();
  let started = false;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (v === null || v === undefined) continue;
    const x = xAt(i);
    const y = yAt(v);
    if (!started) { ctx.moveTo(x, y); started = true; }
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.restore();
}

export function CandlestickChart({
  series,
  levels,
  overlays = {},
  livePrice = null,
  hoverIdx = null,
  onHover,
}) {
  const ref = useRef(null);
  useCanvasSize(ref, []);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !series?.close?.length) return undefined;

    const draw = () => {
      const { ctx, w, h } = prepCanvas(canvas);
      const padL = 10;
      const padR = 66;
      const padT = 12;
      const padB = 22;
      const volH = 44;
      const plotW = w - padL - padR;
      const plotH = h - padT - padB - volH;
      const n = series.close.length;

      // Apply live WebSocket tick to latest bar
      const closes = [...series.close];
      const highs = [...series.high];
      const lows = [...series.low];
      if (livePrice && livePrice > 0) {
        closes[n - 1] = livePrice;
        highs[n - 1] = Math.max(highs[n - 1], livePrice);
        lows[n - 1] = Math.min(lows[n - 1], livePrice);
      }

      let minP = Math.min(...lows.filter((v) => v !== null));
      let maxP = Math.max(...highs.filter((v) => v !== null));
      const extras = [];
      if (overlays.bb) extras.push(...(series.bb_upper || []), ...(series.bb_lower || []));
      if (overlays.sma200) extras.push(...(series.sma200 || []));
      extras.filter((v) => v !== null && v !== undefined).forEach((v) => {
        if (v < minP) minP = v;
        if (v > maxP) maxP = v;
      });
      const pad = (maxP - minP) * 0.06 || 1;
      minP -= pad;
      maxP += pad;

      const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
      const yAt = (p) => padT + ((maxP - p) / (maxP - minP)) * plotH;

      // Grid
      ctx.strokeStyle = 'rgba(255,255,255,0.05)';
      ctx.fillStyle = '#687687';
      ctx.font = '10.5px JetBrains Mono, monospace';
      ctx.textAlign = 'left';
      for (let g = 0; g <= 4; g++) {
        const p = maxP - (g / 4) * (maxP - minP);
        const y = yAt(p);
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(w - padR, y);
        ctx.stroke();
        ctx.fillText(fmtPrice(p), w - padR + 6, y + 3);
      }

      // S/R levels
      if (overlays.levels && levels) {
        (levels.supports || []).forEach((p) => {
          if (p < minP || p > maxP) return;
          const y = yAt(p);
          ctx.save();
          ctx.strokeStyle = 'rgba(16,185,129,0.38)';
          ctx.setLineDash([4, 4]);
          ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
          ctx.restore();
        });
        (levels.resistances || []).forEach((p) => {
          if (p < minP || p > maxP) return;
          const y = yAt(p);
          ctx.save();
          ctx.strokeStyle = 'rgba(239,68,68,0.38)';
          ctx.setLineDash([4, 4]);
          ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
          ctx.restore();
        });
      }

      // Volume
      const vols = series.volume || [];
      const maxV = Math.max(...vols, 1);
      const barW = Math.max(1.5, Math.min(8, (plotW / n) * 0.68));
      const volTop = padT + plotH + 8;
      for (let i = 0; i < n; i++) {
        const bh = ((vols[i] || 0) / maxV) * (volH - 10);
        ctx.fillStyle = closes[i] >= series.open[i] ? 'rgba(16,185,129,0.28)' : 'rgba(239,68,68,0.28)';
        ctx.fillRect(xAt(i) - barW / 2, volTop + (volH - 10 - bh), barW, bh);
      }

      // Candles
      for (let i = 0; i < n; i++) {
        const x = xAt(i);
        const o = series.open[i];
        const c = closes[i];
        const color = c >= o ? '#10b981' : '#ef4444';
        ctx.strokeStyle = color;
        ctx.fillStyle = color;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x, yAt(highs[i]));
        ctx.lineTo(x, yAt(lows[i]));
        ctx.stroke();
        const yt = yAt(Math.max(o, c));
        const yb = yAt(Math.min(o, c));
        ctx.fillRect(x - barW / 2, yt, barW, Math.max(1.2, yb - yt));
      }

      // Overlays
      if (overlays.bb) {
        strokeLine(ctx, series.bb_upper || [], xAt, yAt, 'rgba(148,163,184,0.55)', 1.1, [3, 3]);
        strokeLine(ctx, series.bb_lower || [], xAt, yAt, 'rgba(148,163,184,0.55)', 1.1, [3, 3]);
      }
      if (overlays.sma20) strokeLine(ctx, series.sma20 || [], xAt, yAt, '#3b82f6', 1.3);
      if (overlays.sma50) strokeLine(ctx, series.sma50 || [], xAt, yAt, '#f59e0b', 1.4);
      if (overlays.sma200) strokeLine(ctx, series.sma200 || [], xAt, yAt, '#cbd5e1', 1.4);
      if (overlays.supertrend && series.supertrend) {
        for (let i = 1; i < n; i++) {
          if (series.supertrend[i] == null || series.supertrend[i - 1] == null) continue;
          ctx.strokeStyle = series.supertrend_dir[i] === 1 ? '#10b981' : '#ef4444';
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.moveTo(xAt(i - 1), yAt(series.supertrend[i - 1]));
          ctx.lineTo(xAt(i), yAt(series.supertrend[i]));
          ctx.stroke();
        }
      }

      // Live price marker line
      if (livePrice && livePrice >= minP && livePrice <= maxP) {
        const ly = yAt(livePrice);
        ctx.save();
        ctx.strokeStyle = 'rgba(59,130,246,0.65)';
        ctx.setLineDash([2, 3]);
        ctx.beginPath(); ctx.moveTo(padL, ly); ctx.lineTo(w - padR, ly); ctx.stroke();
        ctx.fillStyle = '#3b82f6';
        ctx.fillRect(w - padR + 2, ly - 8, padR - 4, 16);
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 9.5px JetBrains Mono, monospace';
        ctx.fillText(fmtPrice(livePrice), w - padR + 5, ly + 3);
        ctx.restore();
      }

      // Date ticks
      ctx.fillStyle = '#687687';
      ctx.font = '10.5px JetBrains Mono, monospace';
      const step = Math.max(1, Math.floor(n / 6));
      for (let i = 0; i < n; i += step) {
        const tx = xAt(i);
        ctx.textAlign = i === 0 ? 'left' : (tx > w - padR - 40 ? 'right' : 'center');
        ctx.fillText(String(series.dates[i]).slice(0, 10), i === 0 ? padL : tx, h - 5);
      }

      if (hoverIdx !== null && hoverIdx < n) {
        const cx = xAt(hoverIdx);
        ctx.save();
        ctx.strokeStyle = 'rgba(255,255,255,0.28)';
        ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, h - padB); ctx.stroke();
        ctx.restore();
      }
    };

    draw();
    canvas.addEventListener('canvas-resize', draw);
    return () => canvas.removeEventListener('canvas-resize', draw);
  }, [series, levels, overlays, livePrice, hoverIdx]);

  const handleMove = (e) => {
    if (!onHover || !series?.dates?.length || !ref.current) return;
    const rect = ref.current.getBoundingClientRect();
    const padL = 10;
    const padR = 66;
    const plotW = Math.max(1, rect.width - padL - padR);
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left - padL) / plotW));
    onHover(Math.round(ratio * (series.dates.length - 1)));
  };

  return (
    <canvas
      ref={ref}
      onMouseMove={handleMove}
      onMouseLeave={() => onHover?.(null)}
    />
  );
}

export function RsiChart({ series, hoverIdx = null }) {
  const ref = useRef(null);
  useCanvasSize(ref, []);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !series?.rsi14?.length) return undefined;
    const draw = () => {
      const { ctx, w, h } = prepCanvas(canvas);
      const padL = 10;
      const padR = 66;
      const padT = 8;
      const padB = 8;
      const plotW = w - padL - padR;
      const plotH = h - padT - padB;
      const n = series.rsi14.length;
      const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
      const yAt = (v) => padT + ((100 - v) / 100) * plotH;

      ctx.fillStyle = 'rgba(59,130,246,0.06)';
      ctx.fillRect(padL, yAt(70), plotW, yAt(30) - yAt(70));
      ctx.font = '10px JetBrains Mono, monospace';
      ctx.fillStyle = '#687687';
      [70, 50, 30].forEach((lvl) => {
        const y = yAt(lvl);
        ctx.strokeStyle = lvl === 50 ? 'rgba(255,255,255,0.06)' : 'rgba(255,255,255,0.12)';
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
        ctx.fillText(String(lvl), w - padR + 6, y + 3);
      });
      strokeLine(ctx, series.rsi14, xAt, yAt, '#3b82f6', 1.5);
      if (hoverIdx !== null && hoverIdx < n) {
        const cx = xAt(hoverIdx);
        ctx.save(); ctx.strokeStyle = 'rgba(255,255,255,0.28)'; ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, h - padB); ctx.stroke(); ctx.restore();
      }
    };
    draw();
    canvas.addEventListener('canvas-resize', draw);
    return () => canvas.removeEventListener('canvas-resize', draw);
  }, [series, hoverIdx]);

  return <canvas ref={ref} />;
}

export function MacdChart({ series }) {
  const ref = useRef(null);
  useCanvasSize(ref, []);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !series?.macd?.length) return undefined;
    const draw = () => {
      const { ctx, w, h } = prepCanvas(canvas);
      const padL = 10;
      const padR = 66;
      const padT = 8;
      const padB = 8;
      const plotW = w - padL - padR;
      const plotH = h - padT - padB;
      const n = series.macd.length;
      const all = [...series.macd, ...series.macd_signal, ...series.macd_hist].filter((v) => v != null);
      const absMax = Math.max(...all.map((v) => Math.abs(v)), 1e-6) * 1.15;
      const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
      const yAt = (v) => padT + ((absMax - v) / (2 * absMax)) * plotH;

      ctx.strokeStyle = 'rgba(255,255,255,0.12)';
      ctx.beginPath(); ctx.moveTo(padL, yAt(0)); ctx.lineTo(w - padR, yAt(0)); ctx.stroke();
      const barW = Math.max(1.5, Math.min(6, (plotW / n) * 0.65));
      for (let i = 0; i < n; i++) {
        const v = series.macd_hist[i];
        if (v == null) continue;
        ctx.fillStyle = v >= 0 ? 'rgba(16,185,129,0.5)' : 'rgba(239,68,68,0.5)';
        const y0 = yAt(0);
        const y1 = yAt(v);
        ctx.fillRect(xAt(i) - barW / 2, Math.min(y0, y1), barW, Math.max(1, Math.abs(y1 - y0)));
      }
      strokeLine(ctx, series.macd, xAt, yAt, '#3b82f6', 1.3);
      strokeLine(ctx, series.macd_signal, xAt, yAt, '#f59e0b', 1.2);
    };
    draw();
    canvas.addEventListener('canvas-resize', draw);
    return () => canvas.removeEventListener('canvas-resize', draw);
  }, [series]);

  return <canvas ref={ref} />;
}

export function EquityCurveChart({ primary = [], secondary = null, dates = [] }) {
  const ref = useRef(null);
  useCanvasSize(ref, []);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !primary.length) return undefined;
    const draw = () => {
      const { ctx, w, h } = prepCanvas(canvas);
      const padL = 12;
      const padR = 72;
      const padT = 16;
      const padB = 22;
      const plotW = w - padL - padR;
      const plotH = h - padT - padB;
      const all = [...primary, ...(secondary || [])].filter((v) => v != null);
      let minV = Math.min(...all);
      let maxV = Math.max(...all);
      const pad = (maxV - minV) * 0.08 || Math.max(100, minV * 0.02);
      minV -= pad;
      maxV += pad;
      const n = primary.length;
      const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
      const yAt = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;

      ctx.strokeStyle = 'rgba(255,255,255,0.06)';
      ctx.fillStyle = '#687687';
      ctx.font = '10.5px JetBrains Mono, monospace';
      ctx.textAlign = 'left';
      for (let g = 0; g <= 4; g++) {
        const v = maxV - (g / 4) * (maxV - minV);
        const y = yAt(v);
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
        ctx.fillText(fmtMoney(v, 0), w - padR + 6, y + 3);
      }
      if (secondary?.length) strokeLine(ctx, secondary, xAt, yAt, '#3b82f6', 1.5, [4, 3]);
      const up = primary[primary.length - 1] >= primary[0];
      const lineColor = up ? '#10b981' : '#ef4444';
      strokeLine(ctx, primary, xAt, yAt, lineColor, 2.1);

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(xAt(0), yAt(primary[0]));
      for (let i = 1; i < n; i++) ctx.lineTo(xAt(i), yAt(primary[i]));
      ctx.lineTo(xAt(n - 1), h - padB);
      ctx.lineTo(xAt(0), h - padB);
      ctx.closePath();
      ctx.fillStyle = up ? 'rgba(16,185,129,0.08)' : 'rgba(239,68,68,0.08)';
      ctx.fill();
      ctx.restore();

      ctx.fillStyle = '#687687';
      const step = Math.max(1, Math.floor(n / 5));
      for (let i = 0; i < n; i += step) {
        const tx = xAt(i);
        ctx.textAlign = i === 0 ? 'left' : (tx > w - padR - 40 ? 'right' : 'center');
        ctx.fillText(String(dates[i] || '').slice(0, 10), i === 0 ? padL : tx, h - 5);
      }
    };
    draw();
    canvas.addEventListener('canvas-resize', draw);
    return () => canvas.removeEventListener('canvas-resize', draw);
  }, [primary, secondary, dates]);

  return <canvas ref={ref} />;
}
