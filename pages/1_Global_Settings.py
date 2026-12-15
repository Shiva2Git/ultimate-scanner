import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils.database import get_settings, init_db, save_settings
from utils.ui import apply_global_styles, page_header

st.set_page_config(
    page_title="Global Settings | Ultimate Scanner",
    page_icon="⚙️",
    layout="wide",
)

init_db()
apply_global_styles()
settings = get_settings()

page_header(
    "Global Settings",
    "Configure the NSE data pipeline and the common filters used by the daily scanner.",
    "CONFIGURATION",
)

st.info("This first phase is NSE-only. XAUUSD settings will be added later as a separate market configuration.")

with st.form("global_settings_form"):
    st.subheader("Market data")
    col1, col2 = st.columns(2)

    with col1:
        primary_provider = st.selectbox(
            "Primary data provider",
            ["Angel One SmartAPI", "Yahoo Finance"],
            index=["Angel One SmartAPI", "Yahoo Finance"].index(
                settings.get("primary_data_provider", "Angel One SmartAPI")
            ),
        )
    with col2:
        fallback_provider = st.selectbox(
            "Fallback data provider",
            ["Yahoo Finance", "Angel One SmartAPI"],
            index=["Yahoo Finance", "Angel One SmartAPI"].index(
                settings.get("fallback_data_provider", "Yahoo Finance")
            ),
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
        timezone = st.selectbox(
            "Market timezone",
            ["Asia/Kolkata"],
            index=0,
        )
        st.text_input("Scanner timeframe", value="1 Day (1D)", disabled=True)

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
            "Minimum daily volume",
            min_value=0,
            value=int(float(settings.get("min_daily_volume", "20000"))),
            step=5000,
        )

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
                "primary_data_provider": primary_provider,
                "fallback_data_provider": fallback_provider,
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

st.write("")
with st.expander("Required Angel One Streamlit Secrets"):
    st.code(
        '''DATA_APP_KEY = "your-app-key"
DATA_USER_ID = "your-client-id"
DATA_LOGIN_PIN = "your-login-pin"
DATA_OTP_SEED = "your-totp-seed"''',
        language="toml",
    )
