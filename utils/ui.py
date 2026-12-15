import streamlit as st


def apply_global_styles() -> None:
    st.markdown(
        """
        <style>
        :root {
            --panel: #121D2E;
            --panel-soft: #172438;
            --line: rgba(148, 163, 184, 0.16);
            --muted: #91A1B7;
            --accent: #22C7A9;
        }
        .stApp {
            background:
                radial-gradient(circle at 82% 0%, rgba(34, 199, 169, 0.08), transparent 28%),
                #0B1220;
        }
        [data-testid="stSidebar"] {
            background: #0D1727;
            border-right: 1px solid var(--line);
        }
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
            color: #A9B8CC;
        }
        h1, h2, h3 {
            letter-spacing: -0.035em;
        }
        [data-testid="stMetric"] {
            background: linear-gradient(145deg, #172438, #111C2D);
            border: 1px solid var(--line);
            padding: 18px 18px 14px;
            border-radius: 16px;
        }
        [data-testid="stMetricLabel"] {
            color: #91A1B7;
        }
        [data-testid="stMetricValue"] {
            color: #F4F7FB;
        }
        div[data-testid="stForm"] {
            background: #121D2E;
            border: 1px solid var(--line);
            border-radius: 16px;
            padding: 20px;
        }
        div.stButton > button[kind="primary"] {
            background: #22C7A9;
            color: #07151A;
            border: 0;
            font-weight: 700;
            border-radius: 10px;
        }
        div.stButton > button {
            border-radius: 10px;
        }
        .eyebrow {
            color: #22C7A9;
            text-transform: uppercase;
            letter-spacing: 0.14em;
            font-size: 0.72rem;
            font-weight: 700;
        }
        .muted {
            color: #91A1B7;
        }
        .panel {
            background: linear-gradient(145deg, #172438, #111C2D);
            border: 1px solid rgba(148, 163, 184, 0.16);
            border-radius: 16px;
            padding: 18px 20px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str, eyebrow: str = "ULTIMATE SCANNER") -> None:
    st.markdown(f'<div class="eyebrow">{eyebrow}</div>', unsafe_allow_html=True)
    st.title(title)
    st.caption(subtitle)
