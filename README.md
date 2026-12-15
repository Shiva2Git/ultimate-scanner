# Ultimate Scanner

NSE-first daily candle scanner built with Streamlit.

## Application pages

The first phase contains exactly three pages:

1. Main Dashboard
2. Global Settings
3. Day Candle Scanner

The first phase supports NSE equities only. XAUUSD may be added later as a separate market module.

## Daily market data

Yahoo Finance is the required and only daily OHLCV source for this phase. NSE symbols are resolved using Yahoo Finance's .NS suffix. The daily data adapter is in markets/nse/data_provider.py.

## Run locally

pip install -r requirements.txt
streamlit run app.py

## NSE symbol universe

Place the NSE equity-universe CSV at the configured path (default: equity_l.csv). EQ-series filtering is enabled by default.

## Chart references

Upload chart screenshots and reference images to the charts/ folder in this repository. Use PNG, JPG, JPEG or WEBP. Tell me the filenames or ask me to inspect the charts folder, and I can retrieve and analyse the images.

## Local storage

Application settings, scan runs and signals use SQLite under data/ultimate_scanner.db.
