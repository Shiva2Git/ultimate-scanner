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
    "Find NSE stocks forming your bullish swing-structure pattern on the exact trading date you select.",
    "NSE SCANNER",
)

st.markdown(
    """
    <div class="panel">
      <p><span class="eyebrow">PATTERN MODEL · FIRST VERSION</span></p>
      <h4 style="margin:8px 0 4px">Bullish Impulse → Higher Low → Recovery → Higher High / Breakout</h4>
      <p class="muted">Yahoo Finance daily OHLCV only. Swing points are confirmed using candles available on or before the selected date.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

c1, c2, c3 = st.columns(3)
c1.metric("Market", "NSE")
c2.metric("Timeframe", "1 Day")
c3.metric("Data source", "Yahoo Finance")

st.write("")
date_col, file_col = st.columns([1, 1.4])
with date_col:
    selected_date = st.date_input(
        "Scan date",
        value=default_scan_date,
        max_value=today,
        help="The scanner uses only candles dated on or before this selected NSE session. The selected date itself must have a daily candle.",
    )
with file_col:
    universe_upload = st.file_uploader(
        "Upload NSE equity universe CSV (optional)",
        type=["csv"],
        help="Upload equity_l.csv here, or leave empty to use the CSV configured in Global Settings / repository root.",
    )
    st.caption(
        f"Default file: {settings.get('watchlist_file', 'equity_l.csv')} · "
        "Expected columns: SYMBOL and SERIES (EQ)."
    )

st.caption(
    f"Selected session: {selected_date.strftime('%d %B %Y')} · "
    "A weekend or exchange holiday will not produce daily candle matches."
)

if selected_date == today and now_local.time() < time(15, 45):
    st.warning(
        "Today's daily candle may still be incomplete. For a completed-candle scan, run after 3:45 PM IST or select an earlier trading date."
    )

with st.expander("What counts as this pattern?"):
    st.markdown(
        """
        1. A confirmed swing low followed by a meaningful bullish impulse to a swing high.
        2. A later confirmed pullback low must be higher than the first swing low.
        3. The pullback must retrace between 10% and 90% of the first impulse.
        4. The latest price must not have broken below the higher-low level.
        5. The scanner labels the setup as higher-low forming, bullish recovery, higher-high plus higher-low, or breakout confirmed.

        Swing points use 3 candles on the left and 3 candles on the right. A pivot is therefore only confirmed after those right-side candles exist. The detector never reads candles after the selected scan date.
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
        universe_source = universe_upload if universe_upload is not None else settings.get("watchlist_file", "equity_l.csv")
        symbols, universe_warning = load_nse_symbols(
            universe_source,
            eq_series_only=settings.get("eq_series_only", "true").lower() == "true",
        )
        if universe_warning:
            st.warning(universe_warning)

        progress_text.info(f"Loaded {len(symbols):,} NSE symbols. Downloading daily candles and detecting the pattern...")
        minimum_price = float(settings.get("min_price", "150"))
        maximum_price = float(settings.get("max_price", "3000"))
        minimum_volume = int(float(settings.get("min_daily_volume", "20000")))

        def update_progress(completed: int, total: int, symbol: str) -> None:
            fraction = completed / total if total else 1.0
            progress.progress(
                fraction,
                text=f"Scanned {completed:,} / {total:,} symbols",
            )
            progress_text.caption(f"Last completed symbol: {symbol}")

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
            message=f"Data errors: {stats['counts']['data_error']}",
        )
        saved_signals = save_scan_signals(matches, selected_date.isoformat())

        st.session_state["day_scan_matches"] = matches
        st.session_state["day_scan_stats"] = stats
        st.session_state["day_scan_date"] = selected_date.isoformat()
        st.session_state["day_scan_saved"] = saved_signals
        progress.progress(1.0, text="Scan completed")
        progress_text.success(
            f"Completed: {stats['matches_found']} pattern matches from {stats['symbols_total']} symbols."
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
    st.subheader(f"Pattern matches · {selected_date.strftime('%d %B %Y')}")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Symbols in universe", stats.get("symbols_total", 0))
    m2.metric("Symbols scanned", stats.get("symbols_scanned", 0))
    m3.metric("Pattern matches", stats.get("matches_found", 0))
    m4.metric("New signals saved", st.session_state.get("day_scan_saved", 0))

    if matches:
        display_columns = [
            "Symbol",
            "Stage",
            "Close",
            "Volume",
            "Impulse %",
            "Higher Low %",
            "Higher High %",
            "Retracement %",
            "Swing Low 1",
            "Impulse High",
            "Higher Low",
            "Higher High",
            "Breakout Level",
        ]
        table = pd.DataFrame(
            [{key: row.get(key) for key in display_columns} for row in matches]
        )
        st.dataframe(
            table,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Close": st.column_config.NumberColumn(format="₹%.2f"),
                "Swing Low 1": st.column_config.NumberColumn(format="₹%.2f"),
                "Impulse High": st.column_config.NumberColumn(format="₹%.2f"),
                "Higher Low": st.column_config.NumberColumn(format="₹%.2f"),
                "Higher High": st.column_config.NumberColumn(format="₹%.2f"),
                "Breakout Level": st.column_config.NumberColumn(format="₹%.2f"),
                "Volume": st.column_config.NumberColumn(format="%d"),
            },
        )

        symbols_found = [row["Symbol"] for row in matches]
        selected_symbol = st.selectbox("Inspect matched stock", symbols_found)
        selected_match = next(row for row in matches if row["Symbol"] == selected_symbol)
        pattern = selected_match["_pattern"]

        description = {
            "Higher-Low Forming": "A higher low is confirmed after a bullish impulse. The stock has not yet shown a strong recovery candle.",
            "Bullish Recovery": "The higher-low base is intact and the latest daily candle is recovering.",
            "Higher High + Higher Low": "The stock has confirmed both a higher low and a higher high. The bullish swing structure is established.",
            "Breakout Confirmed": "The selected day's close is above the latest relevant swing-high breakout level.",
        }.get(selected_match["Stage"], "Bullish swing structure detected.")

        st.markdown(
            f'<div class="panel"><div class="eyebrow">{selected_match["Stage"].upper()}</div>'
            f'<h3 style="margin:8px 0 4px">{selected_symbol}</h3>'
            f'<p class="muted">{description}</p></div>',
            unsafe_allow_html=True,
        )

        metric1, metric2, metric3 = st.columns(3)
        metric1.metric("Impulse gain", f'{pattern["impulse_gain_pct"]:.2f}%')
        metric2.metric("Higher-low improvement", f'{pattern["higher_low_pct"]:.2f}%')
        metric3.metric("Pullback retracement", f'{pattern["retracement_pct"]:.2f}%')

        try:
            chart_start = selected_date - timedelta(days=730)
            chart_data = fetch_daily_ohlcv(
                selected_symbol,
                start=chart_start,
                end=selected_date + timedelta(days=1),
            ).tail(120)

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

            for pivot in pattern["pivot_points"]:
                pivot_date = pd.to_datetime(pivot["date"])
                figure.add_trace(
                    go.Scatter(
                        x=[pivot_date],
                        y=[pivot["price"]],
                        mode="markers+text",
                        text=[pivot["kind"]],
                        textposition="top center" if pivot["kind"] == "H" else "bottom center",
                        marker={"size": 11, "symbol": "diamond"},
                        name=f'Swing {pivot["kind"]}',
                    )
                )

            figure.add_hline(
                y=pattern["higher_low"],
                line_dash="dot",
                annotation_text="Higher-low support",
            )
            figure.add_hline(
                y=pattern["breakout_level"],
                line_dash="dash",
                annotation_text="Breakout reference",
            )
            figure.update_layout(
                template="plotly_dark",
                height=560,
                margin={"l": 10, "r": 10, "t": 35, "b": 10},
                xaxis_rangeslider_visible=False,
                legend={"orientation": "h", "y": 1.02, "x": 0},
            )
            st.plotly_chart(figure, use_container_width=True)
        except Exception as exc:
            st.warning(f"Could not load the inspection chart for {selected_symbol}: {exc}")

    else:
        st.info(
            "No stocks matched this pattern on the selected date after applying the Global Settings price and volume filters."
        )

    with st.expander("Scan diagnostics"):
        st.write(
            {
                "No daily candle on selected date": counts.get("no_selected_day_candle", 0),
                "No Yahoo Finance data": counts.get("no_data", 0),
                "Price filter rejected": counts.get("price_filter", 0),
                "Volume filter rejected": counts.get("volume_filter", 0),
                "Pattern not found": counts.get("pattern_not_found", 0),
                "Data errors": counts.get("data_error", 0),
            }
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
    st.info("Choose a trading date and press Scan NSE. The scanner will search the configured equity universe for this pattern.")
