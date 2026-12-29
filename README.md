# ApexQuant — Multi-Asset Trading Bot

### ▶️ [Live Demo (GitHub Pages)](https://sachintha1190.github.io/apexquant-trading-bot/) &nbsp;|&nbsp; [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/sachintha1190/apexquant-trading-bot/blob/main/ApexQuant_Colab.ipynb)

A turnkey, single-command **multi-asset paper trading bot** with an interactive web dashboard, autonomous background scanning loop, historical strategy backtester, and full-spectrum **technical** and **fundamental** analysis.

> The GitHub Pages link runs an interactive browser edition loaded with a real market snapshot (`localStorage` paper trading + client-side backtesting). Run locally below for **live Yahoo Finance scanning**, custom tickers, and autonomous auto-trading.

## Quick Start (Single Command)

```bash
cd /home/antigravity/trading-bot
./run.sh
```

Or cross-platform with Python:

```bash
python3 run.py
```

The launcher checks dependencies (auto-installing any missing package from `requirements.txt`), initializes the **SQLAlchemy** database (`data/apexquant.db`, or PostgreSQL via `DATABASE_URL`), starts the **FastAPI** backend + **WebSocket** (`/ws/live`) & **SSE** (`/api/stream/prices`) live streams + background scanning loop, and serves the built **React + Vite** dashboard on **http://localhost:8000**.

- **Demo Account:** `demo@apexquant.io` / `demo12345` (or click **Create Account** to register your own isolated portfolio).
- **React Dev Server (optional hot reload):** `cd frontend && npm install && npm run dev` (proxies `/api` and `/ws` to `http://127.0.0.1:8000` on port `5173`).

## What It Covers

### Technical Analysis (`technical_analysis.py`)
- **Trend:** SMA (20/50/200), EMA (9/21/55/200), Golden/Death Cross, ADX (+DI/-DI), Ichimoku Cloud, Supertrend, Parabolic SAR, Linear Regression Slope
- **Momentum:** RSI (7/14) + Divergence detection, MACD (12/26/9), Stochastic (%K/%D), Stochastic RSI, Williams %R, CCI (20), ROC (12/24), MFI (14)
- **Volatility:** Bollinger Bands (%B, width), ATR (14) & ATR%, Keltner Channels, TTM Squeeze detection, Historical Volatility (20/60D)
- **Volume:** OBV trend, Rolling VWAP (20), Chaikin Money Flow (20), Accumulation/Distribution Line, Volume Ratio
- **Structure & Patterns:** Classic Pivot Points (PP/R1-R3/S1-S3), Clustered Swing Support & Resistance, Fibonacci Retracements (23.6%–78.6%), Donchian Channels (20), Candlestick patterns (Doji, Hammer, Shooting Star, Engulfing, Piercing/Dark Cloud, Morning/Evening Star, Three White Soldiers/Black Crows)

### Fundamental & Macro Analysis (`fundamental_analysis.py` + `data_provider.py`)
- **Equities:** Valuation (P/E, Forward P/E, PEG, P/B, P/S, EV/EBITDA, EV/Revenue, FCF Yield), Profitability (Gross/Operating/Net margins, ROE, ROA), Growth (YoY Revenue & Earnings), Financial Health (D/E, Current & Quick Ratios, FCF), Analyst Consensus & Target Upside, Dividends, Beta, Short Interest, News Sentiment
- **ETFs:** AUM, Expense Ratio, Distribution Yield, P/E, Beta, Risk-Adjusted Sharpe Proxy, News Sentiment
- **Crypto:** Market Cap tier, 24H Volume / Market Cap liquidity, 7D/30D/90D momentum, Drawdown vs 52W High, Annualized Volatility, Sharpe Proxy, News Sentiment
- **Forex & Commodities:** DXY relative flow, VIX risk regime, 10Y–3M yield curve context, 52W Range positioning, Momentum & Volatility, News Sentiment
- **Global Macro Ribbon:** VIX, S&P 500, US 10Y & 3M yields, Yield Curve spread, and DXY

### Execution, Risk & Backtesting
- **Paper Trading Broker (`paper_broker.py`):** SQLite persistence, realistic slippage & commissions, automated Stop-Loss / Take-Profit exits, equity curve, trade journal, Win Rate, Profit Factor, Drawdown
- **Risk Manager (`risk_manager.py`):** ATR position sizing, max risk/trade, max position allocation, max open positions, daily loss circuit breaker, max drawdown kill-switch, ATR trailing stops
- **Backtester (`backtester.py`):** 4 strategies (`composite_ta`, `trend_following`, `mean_reversion`, `breakout`) with zero-lookahead signal evaluation, Alpha vs Buy & Hold, Sharpe, Sortino, Max Drawdown, and trade-by-trade log

## Data Mode
- Uses **Yahoo Finance** (`yfinance`) for live OHLCV, fundamentals, news, and macro benchmarks with zero API keys required.
- Automatically falls back to deterministic **simulated** data if Yahoo Finance is unreachable or rate-limited, clearly tagged in the dashboard (`Live Feed` vs `Simulated Feed`).

## Disclaimer
This project is a **paper trading simulator** and analytical tool for educational and research purposes only. It is not financial advice and does not place real-money orders.
