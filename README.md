# Ultimate Scanner

NSE-first daily candle scanner built with Streamlit.

## Application pages

The first phase contains exactly three pages:

1. Main Dashboard
2. Global Settings
3. Day Candle Scanner

The first phase supports NSE equities only. XAUUSD may be added later as a separate market module.

## Daily market data

Yahoo Finance is the only daily OHLCV data source in this phase. NSE symbols use Yahoo Finance's .NS suffix.

## Day Candle Scanner pattern

The scanner tests the last three available daily trading sessions ending on the date selected in the date picker.

- Candle 1: bullish; open-to-close gain between 3% and 5%; real body at least 60% of full high-low range; upper and lower wicks each at most 20%.
- Candle 2: bullish or bearish (doji not allowed); real body at most 40% of full range; each wick at most 50%.
- Candle 3: independently bullish or bearish (doji not allowed); same small-body and wick limits as Candle 2.

Price and volume filters are applied to Candle 3 using Global Settings. The scan does not require a breakout. It does not inspect candles after the selected scan date.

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
