from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from markets.nse.data_provider import fetch_daily_ohlcv
from markets.nse.scanner import load_nse_symbols, scan_nse_universe
from utils.database import (
    get_settings,
    init_db,
    record_scan_run,
    save_scan_signals,
)
from utils.ui import apply_global_styles, page_header


INDIA_TZ = ZoneInfo("Asia/Kolkata")
init_db()
apply_global_styles()
settings = get_settings()
today = datetime.now(INDIA_TZ).date()
now_local = datetime.now(INDIA_TZ)
default_scan_date = today if now_local.time() >= time(15, 45) else today - timedelta(days=1)
while default_scan_date.weekday() >= 5:
    default_scan_date -= timedelta(days=1)

page_header(
    "Day Candle Scanner",
    "Find NSE stocks where a strong 3%–5% bullish daily candle is followed by two small consolidation candles, either bullish or bearish.",
    "NSE SCANNER",
)

st.markdown(
    """
    <div class="panel">
      <p><span class="eyebrow">THREE-CANDLE DAILY PATTERN</span></p>
      <h4 style="margin:8px 0 5px">Strong Bullish Impulse → Small Consolidation → Small Consolidation</h4>
      <p class="muted">Candle 1 gain: 3%–5% · Candle 1 body: at least 60% of its range · Candles 2 and 3: bullish or bearish, with bodies no larger than 40% of their ranges.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

c1, c2, c3 = st.columns(3)
c1.metric("Market", "NSE")
c2.metric("Timeframe", "1 Day")
c3.metric("Daily data", "Yahoo Finance")

st.write("")
date_col, file_col = st.columns([1, 1.4])
with date_col:
    selected_date = st.date_input(
        "Scan date (Candle 3)",
        value=default_scan_date,
        max_value=today,
        help="The selected date is Candle 3. Candle 1 and Candle 2 are the two previous available NSE trading sessions.",
    )
with file_col:
    universe_upload = st.file_uploader(
        "Upload NSE equity universe CSV (optional)",
        type=["csv"],
        help="The committed equity_l.csv is used automatically when no upload is selected.",
    )
    st.caption(
        f"Default universe: {settings.get('watchlist_file', 'equity_l.csv')} · "
        "EQ-series filter is applied when the CSV contains a SERIES column."
    )

st.caption(
    f"Pattern window ends on {selected_date.strftime('%d %B %Y')}. "
    "The previous two rows are the previous two trading sessions, not calendar days."
)

if selected_date == today and now_local.time() < time(15, 45):
    st.warning(
        "Today's daily candle may still be incomplete. Run after 3:45 PM IST or choose a previous trading date."
    )

with st.expander("Exact candle rules"):
    st.markdown(
        """
        **Candle 1 — strong bullish impulse**
        - Close must be above open.
        - Open-to-close gain must be between 3.00% and 5.00%, inclusive.
        - Real body must be at least 60% of the full high-to-low range.
        - Upper wick and lower wick must each be no more than 20% of the full range.

        **Candle 2 and Candle 3 — small-body consolidation**
        - Each candle may be bullish (close above open) or bearish (close below open).
        - Doji candles (close equal to open) are not accepted.
        - Each real body must be no more than 40% of its full high-to-low range.
        - Each upper wick and lower wick must be no more than 50% of its full range.

        The scanner tests exactly the last three available daily candles ending on the selected date. It does not require a breakout and does not inspect any later candle.
        """
    )

run_scan = st.button(
    f"Scan NSE for {selected_date.strftime('%d %b %Y')}",
    type="primary",
    use_container_width=True,
    disabled=(selected_date == today and now_local.time() < time(15, 45)),
)

if run_scan:
    started_at = datetime.now(INDIA_TZ).isoformat(timespec="seconds")
    progress = st.progress(0, text="Loading NSE stock universe...")
    progress_text = st.empty()

    try:
        universe_source = (
            universe_upload
            if universe_upload is not None
            else settings.get("watchlist_file", "equity_l.csv")
        )
        symbols, universe_warning = load_nse_symbols(
            universe_source,
            eq_series_only=settings.get("eq_series_only", "true").lower() == "true",
        )
        if universe_warning:
            st.warning(universe_warning)

        progress_text.info(
            f"Loaded {len(symbols):,} NSE symbols. Checking the selected date's last three daily candles..."
        )
        minimum_price = float(settings.get("min_price", "150"))
        maximum_price = float(settings.get("max_price", "3000"))
        minimum_volume = int(float(settings.get("min_daily_volume", "20000")))

        def update_progress(completed: int, total: int, symbol: str) -> None:
            fraction = completed / total if total else 1.0
            progress.progress(
                fraction,
                text=f"Scanned {completed:,} / {total:,} symbols",
            )
            if symbol.startswith("Downloading batch "):
                progress_text.caption(f"{symbol} · {completed:,} / {total:,} symbols processed")
            else:
                progress_text.caption(f"Processed: {symbol}")

        matches, stats = scan_nse_universe(
            symbols,
            selected_date,
            min_price=minimum_price,
            max_price=maximum_price,
            min_daily_volume=minimum_volume,
            progress_callback=update_progress,
        )

        completed_at = datetime.now(INDIA_TZ).isoformat(timespec="seconds")
        status = "COMPLETED_WITH_ERRORS" if stats["counts"]["data_error"] else "COMPLETED"
        record_scan_run(
            selected_date=selected_date.isoformat(),
            started_at=started_at,
            completed_at=completed_at,
            status=status,
            symbols_scanned=int(stats["symbols_scanned"]),
            matches_found=int(stats["matches_found"]),
            message=f"Yahoo Finance 3-candle pattern. Data errors: {stats['counts']['data_error']}",
        )
        saved_signals = save_scan_signals(matches, selected_date.isoformat())

        st.session_state["day_scan_matches"] = matches
        st.session_state["day_scan_stats"] = stats
        st.session_state["day_scan_date"] = selected_date.isoformat()
        st.session_state["day_scan_saved"] = saved_signals
        progress.progress(1.0, text="Scan completed")
        progress_text.success(
            f"Completed: {stats['matches_found']} matches from {stats['symbols_total']} NSE symbols."
        )
    except FileNotFoundError as exc:
        progress.empty()
        progress_text.error(str(exc))
    except Exception as exc:
        progress.empty()
        progress_text.error(f"Scanner failed: {exc}")

if st.session_state.get("day_scan_date") == selected_date.isoformat():
    matches = st.session_state.get("day_scan_matches", [])
    stats = st.session_state.get("day_scan_stats", {})
    counts = stats.get("counts", {})

    st.write("")
    st.subheader(f"Three-candle matches · {selected_date.strftime('%d %B %Y')}")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Symbols in universe", stats.get("symbols_total", 0))
    m2.metric("Symbols scanned", stats.get("symbols_scanned", 0))
    m3.metric("Pattern matches", stats.get("matches_found", 0))
    m4.metric("New signals saved", st.session_state.get("day_scan_saved", 0))

    if matches:
        display_columns = [
            "Symbol",
            "Candle 1 Date",
            "Candle 1 Gain %",
            "Candle 1 Body %",
            "Candle 2 Date",
            "Candle 2 Body %",
            "Candle 3 Date",
            "Candle 3 Body %",
            "Close",
            "Volume",
        ]
        table = pd.DataFrame(
            [{key: row.get(key) for key in display_columns} for row in matches]
        )
        st.dataframe(
            table,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Candle 1 Gain %": st.column_config.NumberColumn(format="%.2f%%"),
                "Candle 1 Body %": st.column_config.NumberColumn(format="%.2f%%"),
                "Candle 2 Body %": st.column_config.NumberColumn(format="%.2f%%"),
                "Candle 3 Body %": st.column_config.NumberColumn(format="%.2f%%"),
                "Close": st.column_config.NumberColumn(format="₹%.2f"),
                "Volume": st.column_config.NumberColumn(format="%d"),
            },
        )

        symbols_found = [row["Symbol"] for row in matches]
        selected_symbol = st.selectbox("Inspect matched stock", symbols_found)
        selected_match = next(row for row in matches if row["Symbol"] == selected_symbol)
        pattern = selected_match["_pattern"]

        st.markdown(
            f'<div class="panel"><div class="eyebrow">PATTERN FORMED</div>'
            f'<h3 style="margin:8px 0 4px">{selected_symbol}</h3>'
            f'<p class="muted">Candle 1 gained {pattern["candle_1_gain_pct"]:.2f}%. '
            f'The next two daily candles are small-body consolidation candles; either candle may be bullish or bearish.</p></div>',
            unsafe_allow_html=True,
        )

        metric1, metric2, metric3 = st.columns(3)
        metric1.metric("Candle 1 gain", f'{pattern["candle_1_gain_pct"]:.2f}%')
        metric2.metric("Candle 1 body", f'{pattern["candle_1_body_pct"]:.2f}%')
        metric3.metric(
            "Candle 2 / Candle 3 bodies",
            f'{pattern["candle_2_body_pct"]:.1f}% / {pattern["candle_3_body_pct"]:.1f}%',
        )

        candle_details = pd.DataFrame(
            [
                {
                    "Candle": "Candle 1 · Bullish impulse",
                    "Date": pattern["candle_1_date"],
                    "Open": pattern["candle_1_open"],
                    "High": pattern["candle_1_high"],
                    "Low": pattern["candle_1_low"],
                    "Close": pattern["candle_1_close"],
                    "Body %": pattern["candle_1_body_pct"],
                },
                {
                    "Candle": "Candle 2 · Consolidation",
                    "Date": pattern["candle_2_date"],
                    "Open": pattern["candle_2_open"],
                    "High": pattern["candle_2_high"],
                    "Low": pattern["candle_2_low"],
                    "Close": pattern["candle_2_close"],
                    "Body %": pattern["candle_2_body_pct"],
                },
                {
                    "Candle": "Candle 3 · Consolidation",
                    "Date": pattern["candle_3_date"],
                    "Open": pattern["candle_3_open"],
                    "High": pattern["candle_3_high"],
                    "Low": pattern["candle_3_low"],
                    "Close": pattern["candle_3_close"],
                    "Body %": pattern["candle_3_body_pct"],
                },
            ]
        )
        with st.expander("View exact OHLC values for the three candles", expanded=True):
            st.dataframe(
                candle_details,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Open": st.column_config.NumberColumn(format="₹%.2f"),
                    "High": st.column_config.NumberColumn(format="₹%.2f"),
                    "Low": st.column_config.NumberColumn(format="₹%.2f"),
                    "Close": st.column_config.NumberColumn(format="₹%.2f"),
                    "Body %": st.column_config.NumberColumn(format="%.2f%%"),
                },
            )

        try:
            chart_start = selected_date - timedelta(days=120)
            chart_data = fetch_daily_ohlcv(
                selected_symbol,
                start=chart_start,
                end=selected_date + timedelta(days=1),
            )

            figure = go.Figure(
                data=[
                    go.Candlestick(
                        x=chart_data.index,
                        open=chart_data["Open"],
                        high=chart_data["High"],
                        low=chart_data["Low"],
                        close=chart_data["Close"],
                        name=selected_symbol,
                    )
                ]
            )

            labels = [
                ("C1 · 3–5% bullish", pattern["candle_1_date"], pattern["candle_1_high"]),
                ("C2 · consolidation", pattern["candle_2_date"], pattern["candle_2_high"]),
                ("C3 · consolidation", pattern["candle_3_date"], pattern["candle_3_high"]),
            ]
            for label, candle_date, candle_high in labels:
                figure.add_annotation(
                    x=pd.to_datetime(candle_date),
                    y=candle_high,
                    text=label,
                    showarrow=True,
                    arrowhead=2,
                    ax=0,
                    ay=-35,
                )

            figure.add_hline(
                y=pattern["candle_1_open"],
                line_dash="dot",
                annotation_text="Candle 1 open",
            )
            figure.update_layout(
                template="plotly_dark",
                height=560,
                margin={"l": 10, "r": 10, "t": 50, "b": 10},
                xaxis_rangeslider_visible=False,
                legend={"orientation": "h", "y": 1.02, "x": 0},
            )
            st.plotly_chart(figure, use_container_width=True)
        except Exception as exc:
            st.warning(f"Could not load the inspection chart for {selected_symbol}: {exc}")
    else:
        st.info(
            "No stocks matched all three candle conditions on the selected date after applying the Global Settings price and volume filters."
        )

    with st.expander("Scan diagnostics"):
        st.caption(
            f"Download mode: {stats.get('download_mode', 'Yahoo Finance')} · "
            f"Batch size: {stats.get('batch_size', 1)} · "
            f"Download threads: {stats.get('download_threads', 1)}"
        )
        st.write(
            {
                "No Yahoo Finance data": counts.get("no_data", 0),
                "No daily candle on selected date": counts.get("no_selected_day_candle", 0),
                "Fewer than three daily candles": counts.get("insufficient_daily_candles", 0),
                "Price filter rejected": counts.get("price_filter", 0),
                "Volume filter rejected": counts.get("volume_filter", 0),
                "Three-candle pattern not found": counts.get("pattern_not_found", 0),
                "Data errors": counts.get("data_error", 0),
            }
        )
        failures = stats.get("pattern_failures", {})
        if failures:
            st.markdown("**Which candle rules were not satisfied?**")
            failure_table = pd.DataFrame(
                [
                    {"Failed condition": name, "Stocks affected": count}
                    for name, count in sorted(
                        failures.items(),
                        key=lambda item: (-item[1], item[0]),
                    )
                ]
            )
            st.dataframe(failure_table, use_container_width=True, hide_index=True)
            st.caption(
                "A stock can fail multiple conditions, so these counts may add up to more than the pattern-not-found total."
            )

        errors = stats.get("errors", [])
        if errors:
            st.caption("First data errors")
            for error in errors:
                st.text(error)

elif "day_scan_date" in st.session_state:
    st.info(
        f"Previous scan was for {st.session_state['day_scan_date']}. Select that date again to view its results, or run a new scan."
    )
else:
    st.info(
        "Choose a trading date and press Scan NSE. The scanner will test exactly three daily candles per stock: one strong bullish impulse followed by two small-body consolidation candles that may be bullish or bearish."
    )
