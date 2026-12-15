# Ultimate Scanner

NSE-first market scanner built with Streamlit.

## Initial scope

The first release contains exactly three application pages:

1. Main Dashboard
2. Global Settings
3. Day Candle Scanner

The architecture is NSE-only for the first phase. A separate market adapter can be added for XAUUSD in a later phase without mixing its data or settings with NSE.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## NSE data credentials

Add credentials to Streamlit secrets. Do not commit real credentials.

```toml
DATA_APP_KEY = "your-angel-one-app-key"
DATA_USER_ID = "your-angel-one-client-id"
DATA_LOGIN_PIN = "your-angel-one-pin"
DATA_OTP_SEED = "your-angel-one-totp-seed"
```

Yahoo Finance is planned as the fallback data source. Daily candle detection rules and live data execution will be added after the scanner specification is finalized.

## Local storage

Application settings, scan runs and signals use SQLite under `data/ultimate_scanner.db`.
