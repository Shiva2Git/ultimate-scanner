import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils.database import get_settings, init_db
from utils.ui import apply_global_styles, page_header

st.set_page_config(
    page_title="Day Candle Scanner | Ultimate Scanner",
    page_icon="🕯️",
    layout="wide",
)

init_db()
apply_global_styles()
settings = get_settings()

page_header(
    "Day Candle Scanner",
    "Scan NSE equities using daily OHLCV candles and review the stocks that match the selected pattern rules.",
    "NSE SCANNER",
)

c1, c2, c3 = st.columns(3)
c1.metric("Market", "NSE")
c2.metric("Timeframe", "1 Day")
c3.metric("Universe", "EQ series" if settings.get("eq_series_only", "true") == "true" else "Configured CSV")

st.write("")
left, right = st.columns([1.4, 1])
with left:
    st.subheader("Scanner configuration")
    st.markdown(
        f"""
        <div class="panel">
          <p><span class="eyebrow">DATA SOURCE</span></p>
          <h4>{settings.get("primary_data_provider", "Angel One SmartAPI")}</h4>
          <p class="muted">Fallback: {settings.get("fallback_data_provider", "Yahoo Finance")}</p>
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
    st.subheader("Scanner engine")
    st.markdown(
        """
        <div class="panel">
          <h4>Daily candle engine</h4>
          <p class="muted">The page and NSE configuration are ready. Pattern rules, OHLCV retrieval, scan execution and match persistence are the next implementation layer.</p>
          <p class="muted">No placeholder or simulated matches are shown as real trading signals.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

st.write("")
st.subheader("Pattern matches")
st.caption("Matched stocks will appear here after we finalize the daily candle pattern specification and connect the data feed.")
st.info("Scanner rules are intentionally not guessed. The next step is to define the exact daily candle setup, then wire the live and historical scan using the same rule engine.")
