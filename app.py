import streamlit as st

from utils.database import init_db
from utils.ui import apply_global_styles

st.set_page_config(
    page_title="Ultimate Scanner | NSE",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_db()
apply_global_styles()

pages = {
    "Workspace": [
        st.Page(
            "pages/1_Main_Dashboard.py",
            title="Main Dashboard",
            icon="📊",
            default=True,
        ),
        st.Page(
            "pages/2_Day_Candle_Scanner.py",
            title="Day Candle Scanner",
            icon="🕯️",
        ),
        st.Page(
            "pages/3_Intraday_Scanner.py",
            title="Intraday Strategy Scanner",
            icon="⚡",
        ),
        st.Page(
            "pages/4_Historical_Backtest.py",
            title="Intraday Historical Backtest",
            icon="🧪",
        ),
    ],
    "Configuration": [
        st.Page(
            "pages/1_Global_Settings.py",
            title="Global Settings",
            icon="⚙️",
        ),
    ],
}

with st.sidebar:
    st.markdown("## 📈 Ultimate Scanner")
    st.caption("NSE-first market intelligence")
    st.divider()
    st.markdown(
        '<div class="muted">Phase 1 · NSE Equities<br>Gold market integration comes later.</div>',
        unsafe_allow_html=True,
    )

navigation = st.navigation(pages)
navigation.run()
