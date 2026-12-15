import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils.database import get_settings, init_db, save_settings
from utils.ui import apply_global_styles, page_header

init_db()
apply_global_styles()
settings = get_settings()

page_header(
    "Global Settings",
    "Configure the NSE stock universe, common price filters and notifications for the daily and intraday scanners.",
    "CONFIGURATION",
)

st.info("This first phase is NSE-only. XAUUSD settings will be added later as a separate market configuration.")

with st.form("global_settings_form"):
    st.subheader("Daily market data")
    st.markdown(
        """
        <div class="panel">
          <p><span class="eyebrow">REQUIRED OHLCV SOURCE</span></p>
          <h3 style="margin:8px 0 2px">Yahoo Finance</h3>
          <p class="muted">Daily, 5m and 15m candles · NSE ticker suffix .NS · No alternate provider in this phase</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()
    st.subheader("NSE stock universe")
    c1, c2 = st.columns(2)
    with c1:
        watchlist_file = st.text_input(
            "Equity universe file",
            value=settings.get("watchlist_file", "equity_l.csv"),
            help="CSV containing the NSE equity symbols. EQ series filtering is enabled by default.",
        )
        eq_series_only = st.checkbox(
            "Only scan EQ series",
            value=settings.get("eq_series_only", "true").lower() == "true",
        )
    with c2:
        timezone = st.selectbox("Market timezone", ["Asia/Kolkata"], index=0)
        st.text_input("Day Candle timeframe", value="1 Day (1D)", disabled=True)
        st.text_input("Intraday timeframes", value="5m and 15m", disabled=True)
        st.caption("Intraday EMA settings are fixed at 9 and 20. Session VWAP is calculated automatically.")

    st.divider()
    st.subheader("Common stock filters")
    f1, f2, f3 = st.columns(3)
    with f1:
        min_price = st.number_input(
            "Minimum price (₹)",
            min_value=0.0,
            value=float(settings.get("min_price", "150")),
            step=10.0,
        )
    with f2:
        max_price = st.number_input(
            "Maximum price (₹)",
            min_value=0.0,
            value=float(settings.get("max_price", "3000")),
            step=10.0,
        )
    with f3:
        min_daily_volume = st.number_input(
            "Minimum daily volume (shares)",
            min_value=0,
            value=int(float(settings.get("min_daily_volume", "20000"))),
            step=5000,
            help="Used by the Day Candle Scanner and as the minimum cumulative traded volume in the selected session for the Intraday Strategy Scanner.",
        )

    st.caption("The intraday scanner checks this threshold against the selected session's cumulative traded shares. Default: 20,000.")
    st.divider()
    st.subheader("Notifications")
    telegram_enabled = st.checkbox(
        "Enable Telegram alerts",
        value=settings.get("telegram_enabled", "false").lower() == "true",
    )
    st.caption("Telegram bot credentials will be read from Streamlit Secrets, not stored in the settings database.")

    submitted = st.form_submit_button("Save Global Settings", type="primary", use_container_width=True)

if submitted:
    if min_price >= max_price:
        st.error("Minimum price must be lower than maximum price.")
    elif not watchlist_file.strip():
        st.error("Enter the NSE equity universe CSV filename.")
    else:
        save_settings(
            {
                "watchlist_file": watchlist_file.strip(),
                "eq_series_only": eq_series_only,
                "min_price": min_price,
                "max_price": max_price,
                "min_daily_volume": min_daily_volume,
                "timezone": timezone,
                "telegram_enabled": telegram_enabled,
            }
        )
        st.success("Global settings saved.")
        st.rerun()

with st.expander("Chart reference uploads"):
    st.markdown(
        "Add your chart screenshots to the repository's charts/ folder. Supported formats: PNG, JPG, JPEG and WEBP. I can retrieve these files from the connected GitHub repository for visual pattern analysis."
    )
