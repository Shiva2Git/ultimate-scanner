import streamlit as st

from utils.database import get_dashboard_metrics, get_recent_signals, init_db
from utils.ui import apply_global_styles, page_header

st.set_page_config(
    page_title="Ultimate Scanner | NSE",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_db()
apply_global_styles()

with st.sidebar:
    st.markdown("## 📈 Ultimate Scanner")
    st.caption("NSE-first market intelligence")
    st.divider()
    st.markdown("**Workspace**")
    st.caption("Main Dashboard")
    st.caption("Global Settings")
    st.caption("Day Candle Scanner")
    st.divider()
    st.markdown(
        '<div class="muted">Phase 1 · NSE Equities<br>Gold market integration comes later.</div>',
        unsafe_allow_html=True,
    )

metrics = get_dashboard_metrics()
last_scan = metrics["last_scan"]

page_header(
    "NSE Market Dashboard",
    "A unified workspace for daily candle scanning, matched stocks and scanner health.",
)

status_col, market_col, timeframe_col = st.columns([1.2, 1, 1])
with status_col:
    status = "Ready for setup" if not last_scan else str(last_scan["status"]).replace("_", " ").title()
    st.markdown(
        f'<div class="panel"><div class="eyebrow">SCANNER STATUS</div>'
        f'<h3 style="margin:8px 0 2px">{status}</h3>'
        f'<span class="muted">NSE daily scanner</span></div>',
        unsafe_allow_html=True,
    )
with market_col:
    st.markdown(
        '<div class="panel"><div class="eyebrow">ACTIVE MARKET</div>'
        '<h3 style="margin:8px 0 2px">🇮🇳 NSE</h3>'
        '<span class="muted">Equity · EQ series</span></div>',
        unsafe_allow_html=True,
    )
with timeframe_col:
    st.markdown(
        '<div class="panel"><div class="eyebrow">SCAN TIMEFRAME</div>'
        '<h3 style="margin:8px 0 2px">1 Day</h3>'
        '<span class="muted">Daily OHLCV candles</span></div>',
        unsafe_allow_html=True,
    )

st.write("")
m1, m2, m3 = st.columns(3)
m1.metric("Today's signals", metrics["today_signals"])
m2.metric("Total recorded signals", metrics["total_signals"])
m3.metric(
    "Last scan matches",
    last_scan["matches_found"] if last_scan else "—",
)

st.write("")
left, right = st.columns([1.5, 1])
with left:
    st.subheader("Recent NSE signals")
    recent = get_recent_signals(10)
    if recent:
        st.dataframe(recent, use_container_width=True, hide_index=True)
    else:
        st.info("No signals recorded yet. Daily candle detection will populate this table once the scanner rules are connected.")

with right:
    st.subheader("System overview")
    st.markdown(
        """
        <div class="panel">
          <p><span class="eyebrow">DATA PIPELINE</span></p>
          <h4>Angel One SmartAPI</h4>
          <p class="muted">Primary market-data provider</p>
          <hr style="border-color:rgba(148,163,184,.16)">
          <h4>Yahoo Finance</h4>
          <p class="muted">Fallback market-data provider</p>
          <hr style="border-color:rgba(148,163,184,.16)">
          <h4>SQLite</h4>
          <p class="muted">Local settings, scan runs and signal records</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

st.write("")
st.caption("Phase 1 is NSE-only. XAUUSD will be introduced as a separate market module in a later phase.")
