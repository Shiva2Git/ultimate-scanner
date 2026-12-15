import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from markets.nse.data_provider import fetch_daily_ohlcv
from utils.database import get_settings, init_db
from utils.ui import apply_global_styles, page_header

init_db()
apply_global_styles()
settings = get_settings()

page_header(
    "Day Candle Scanner",
    "NSE daily OHLCV data from Yahoo Finance, ready for the daily candle pattern engine.",
    "NSE SCANNER",
)

c1, c2, c3 = st.columns(3)
c1.metric("Market", "NSE")
c2.metric("Timeframe", "1 Day")
c3.metric("Data source", "Yahoo Finance")

st.write("")
left, right = st.columns([1.3, 1])
with left:
    st.subheader("Scanner configuration")
    st.markdown(
        f"""
        <div class="panel">
          <p><span class="eyebrow">DAILY DATA SOURCE</span></p>
          <h4>Yahoo Finance</h4>
          <p class="muted">NSE symbols use the .NS suffix</p>
          <hr style="border-color:rgba(148,163,184,.16)">
          <p><span class="eyebrow">STOCK UNIVERSE</span></p>
          <h4>{settings.get("watchlist_file", "equity_l.csv")}</h4>
          <p class="muted">EQ series only: {"Yes" if settings.get("eq_series_only", "true") == "true" else "No"}</p>
          <hr style="border-color:rgba(148,163,184,.16)">
          <p><span class="eyebrow">PRICE FILTER</span></p>
          <h4>₹{float(settings.get("min_price", "150")):,.2f} – ₹{float(settings.get("max_price", "3000")):,.2f}</h4>
          <p class="muted">Minimum daily volume: {int(float(settings.get("min_daily_volume", "20000"))):,}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

with right:
    st.subheader("Daily data connection test")
    test_symbol = st.text_input("NSE symbol", value="RELIANCE", help="Enter the NSE symbol without the .NS suffix.")
    lookback = st.selectbox("Data history", ["3mo", "6mo", "1y", "2y", "5y"], index=2)
    load_data = st.button("Load daily candles", type="primary", use_container_width=True)

    if load_data:
        if not test_symbol.strip():
            st.error("Enter an NSE symbol.")
        else:
            with st.spinner(f"Fetching {test_symbol.upper().strip()} daily candles from Yahoo Finance..."):
                try:
                    candles = fetch_daily_ohlcv(test_symbol, period=lookback)
                    st.session_state["daily_data_preview"] = candles.tail(30)
                    st.session_state["daily_data_symbol"] = test_symbol.upper().strip()
                except Exception as exc:
                    st.error(f"Yahoo Finance data request failed: {exc}")

if "daily_data_preview" in st.session_state:
    st.write("")
    st.subheader(f"{st.session_state.get('daily_data_symbol', '')} · Latest daily candles")
    st.dataframe(st.session_state["daily_data_preview"], use_container_width=True)

st.write("")
st.subheader("Pattern matches")
st.caption("The Yahoo Finance daily data adapter is connected. Pattern detection and full-universe scanning will be added after the daily candle rules are finalized.")
st.info("No strategy matches are generated yet. This prevents test or placeholder data from appearing as genuine trading signals.")
