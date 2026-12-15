import streamlit as st

from utils.database import get_dashboard_metrics, get_recent_signals
from utils.ui import page_header

metrics = get_dashboard_metrics()
last_scan = metrics["last_scan"]

page_header(
    "Main Dashboard",
    "Your NSE workspace for daily and intraday strategies, matched stocks and scanner health.",
)

status_col, market_col, timeframe_col = st.columns([1.2, 1, 1])
with status_col:
    status = "Ready for setup" if not last_scan else str(last_scan["status"]).replace("_", " ").title()
    st.markdown(
        f'<div class="panel"><div class="eyebrow">SCANNER STATUS</div>'
        f'<h3 style="margin:8px 0 2px">{status}</h3>'
        f'<span class="muted">NSE daily + intraday scanners</span></div>',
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
        '<div class="panel"><div class="eyebrow">DATA SOURCE</div>'
        '<h3 style="margin:8px 0 2px">Yahoo Finance</h3>'
        '<span class="muted">Daily + intraday · 1D / 1H / 15m / 5m</span></div>',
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
          <p><span class="eyebrow">MARKET DATA PIPELINE</span></p>
          <h4>Yahoo Finance</h4>
          <p class="muted">Daily, 1H, 15m and 5m NSE OHLCV data</p>
          <hr style="border-color:rgba(148,163,184,.16)">
          <h4>SQLite</h4>
          <p class="muted">Local settings, scan runs and signal records</p>
          <hr style="border-color:rgba(148,163,184,.16)">
          <h4>Chart references</h4>
          <p class="muted">Repository charts/ folder</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

st.write("")
st.caption("Phase 1 is NSE-only. XAUUSD will be introduced as a separate market module in a later phase.")
