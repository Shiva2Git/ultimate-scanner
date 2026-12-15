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

## NSE Pattern Scanner

The NSE Pattern Scanner evaluates the bullish impulse-and-consolidation pattern on 1D, 1H, 15m and 5m candles. It uses the NSE EQ universe from `equity_l.csv`.

The default **Impulse Pattern Watchlist** has two result stages:

- **FORMING**: a qualifying bullish impulse is followed by 1–5 tight consolidation candles. Every consolidation candle closes at or above the 38.2% retracement of the impulse candle's Open-to-Close body; a wick may dip below the level if the close holds above it. Consolidation highs remain at or below the impulse high; a retest is allowed, but a move above the impulse high is not part of the base. These rows are watchlist candidates, not BUY entries.
- **BREAKOUT**: the latest completed candle closes above the consolidation high and passes the bullish candle, EMA and relative-volume checks.

Impulse requirements: bullish candle, body at least 60% of its full high-low range, body at least 0.8 × ATR(14), and volume at least 1.2 × the previous 20 candles' average. Each consolidation candle has body at most 50% of its range and range at most 75% of the impulse range.

Trend filter: EMA 9 > EMA 20 and latest close > EMA 9. On 5m, 15m and 1H, latest price must also be above session VWAP. On 1D, VWAP is not used because a daily candle does not provide a meaningful session VWAP. The daily detector compares the impulse, base and breakout across successive daily candles; intraday patterns must form within the same trading session.

The configured Global Settings volume minimum applies to the completed daily candle's volume on 1D and to cumulative session volume on 1H/15m/5m. Only completed candles are evaluated; an unfinished current daily or intraday candle is excluded. Each selected timeframe is scanned independently.

The scanner also retains **Combined BUY Signals** mode, which preserves VWAP Pullback Continuation OR Impulse & Consolidation Breakout. The VWAP pullback setup is intraday-only; on 1D, the combined option evaluates the impulse-breakout path only.

Yahoo Finance daily OHLCV is used for 1D. Yahoo Finance intraday OHLCV is used for 1H, 15m and 5m. The scanner fetches additional warm-up history for EMA, ATR and relative-volume calculations. Full-universe scans may be affected by Yahoo rate limits and Streamlit Cloud resource limits.

## Intraday Historical Backtest

The historical backtest uses the BUY strategy detector for selected NSE EQ symbols on 5m or 15m candles. The separate NSE Pattern Scanner supports 1D, 1H, 15m and 5m watchlist scanning.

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
