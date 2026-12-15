# Ultimate Scanner

NSE-first daily and intraday scanner built with Streamlit.

## Application pages

The NSE phase contains five pages:

1. Main Dashboard
2. Global Settings
3. Day Candle Scanner
4. Intraday Strategy Scanner
5. Intraday Historical Backtest

The first phase supports NSE equities only. XAUUSD may be added later as a separate market module.

## Daily market data

Yahoo Finance is the only daily OHLCV data source in this phase. NSE symbols use Yahoo Finance's .NS suffix.

## Day Candle Scanner pattern

The scanner tests the last three available daily trading sessions ending on the date selected in the date picker.

- Candle 1: bullish; open-to-close gain between 3% and 5%; real body at least 60% of full high-low range; upper and lower wicks each at most 20%.
- Candle 2: bullish or bearish (doji not allowed); real body at most 40% of full range; each wick at most 50%.
- Candle 3: independently bullish or bearish (doji not allowed); same small-body and wick limits as Candle 2.

Price and volume filters are applied to Candle 3 using Global Settings. The scan does not require a breakout. It does not inspect candles after the selected scan date.

## Intraday Strategy Scanner

The intraday scanner evaluates NSE EQ symbols on 5-minute and 15-minute candles. One combined BUY-only strategy contains two alternative entry paths: VWAP Pullback Continuation OR Impulse and Consolidation Breakout. Either setup can generate a signal; both do not need to trigger together.

- Indicators: EMA 9, EMA 20, session VWAP, ATR(14), and relative volume against the previous 20 bars.
- VWAP Pullback Continuation (BUY only): EMA 9 > EMA 20 with rising EMA 20; the prior candle must test the VWAP zone within -0.50 to +0.20 ATR; the latest candle must close above the pullback candle's high, EMA 9 and VWAP. Confirmation volume must be at least 1.0 × the previous 20-bar average.
- Impulse and Consolidation Breakout: impulse body at least 60% of its range and 0.8 × ATR(14), with volume at least 1.2 × the previous 20-bar average; followed by 1–5 same-session consolidation candles with body at most 50% and range at most 75% of the impulse range. Every consolidation candle must close at or above the 38.2% retracement of the bullish impulse candle's Open-to-Close body (a wick may dip below if its close holds above); consolidation highs must remain below the impulse high. The breakout candle body must be at least 50% and its completed close must exceed the consolidation high, EMA 9 and VWAP, with volume at least 1.2 × the previous 20-bar average.
- Both entry paths are BUY-only. Consolidation candles may be bullish or bearish; bearish trend and breakout setups are ignored. If both paths trigger on the same candle, the scanner emits one combined result.
- Only completed candles are used. EMA calculations continue across sessions; VWAP and cumulative session volume reset each session.
- Common price limits and the minimum daily-volume threshold come from Global Settings. The intraday scanner requires at least the configured cumulative traded volume in the selected session (default 20,000 shares), in addition to the existing relative-volume confirmations for each setup.

Yahoo Finance intraday data is limited to the most recent 60 days. This provider is used for recent intraday scans and is not a long-history tick-data archive.

## Intraday Historical Backtest

The historical backtest uses the same combined BUY strategy detector as the live Intraday Strategy Scanner. It supports selected NSE EQ symbols on 5m or 15m candles over Yahoo Finance's recent intraday history window.

- Signal is evaluated at the completed candle close; simulated entry is the next candle OPEN.
- Exit is the last available candle CLOSE in the same session. Positions do not carry overnight.
- One trade per symbol per trading session is allowed.
- The configured minimum session volume (default 20,000 shares) must already be reached at the signal candle.
- Position quantity is the whole-share amount affordable from the selected capital per trade.
- Estimated round-trip charges and per-side slippage are configurable and shown separately from gross P&L.
- No stop-loss or target is added; this first backtest phase uses a same-session time exit.
- Select one completed trading date per run; the engine fetches a 10-calendar-day warm-up before that date.
- All NSE EQ symbols from the configured equity universe are selected by default. A custom subset can be selected by turning off the all-stocks option.
- Historical downloads are processed in batches of 50 symbols to avoid a single oversized Yahoo Finance request. Full-universe runs may take longer and can be affected by Yahoo rate limits or Streamlit Cloud resource limits.

Backtest outputs include net/gross P&L, win rate, profit factor, drawdown, an equity curve and a downloadable trade log. Results depend on Yahoo historical data quality and the explicit execution assumptions; they are not evidence of future profitability.

## Yahoo download performance

The Day Candle Scanner requests daily history in 50-symbol groups, with up to eight concurrent yfinance download workers. Successful symbol/date-range results are cached in the running app for six hours; empty symbol results are cached for twenty minutes. Temporary batch failures are retried and are not cached. Missing Yahoo ticker data is reported separately from request failures.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## NSE symbol universe

The default file is `equity_l.csv` in the repository root. EQ-series filtering is enabled when the CSV includes a `SERIES` column. The scanner also supports uploading a CSV directly on its page.

## Chart references

Upload reference screenshots to the `charts/` folder using PNG, JPG, JPEG or WEBP.

## Local storage

Application settings, scan runs and signals use SQLite under `data/ultimate_scanner.db`.
