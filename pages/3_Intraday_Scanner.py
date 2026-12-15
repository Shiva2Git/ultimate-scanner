from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from markets.nse.intraday_scanner import load_intraday_universe, scan_intraday_universe
from markets.nse.intraday_strategies import COMBINED_STRATEGY
from utils.database import (
    get_settings,
    init_db,
    record_intraday_scan_run,
    save_intraday_scan_signals,
)
from utils.ui import apply_global_styles, page_header

INDIA_TZ = ZoneInfo("Asia/Kolkata")
TIMEFRAMES = ["5m", "15m"]
STRATEGIES = [COMBINED_STRATEGY]

init_db()
apply_global_styles()
settings = get_settings()
now_local = datetime.now(INDIA_TZ)
today = now_local.date()
earliest_date = today - timedelta(days=49)

page_header(
    "Intraday Strategy Scanner",
    "Scan NSE EQ stocks with one combined BUY strategy: VWAP pullback continuation OR impulse-consolidation breakout, using 5m and 15m candles.",
    "INTRADAY SCANNER",
)

st.markdown(
    """
    <div class="panel">
      <p><span class="eyebrow">INTRADAY TREND FRAMEWORK</span></p>
      <h4 style="margin:8px 0 5px">EMA 9 · EMA 20 · Session VWAP</h4>
      <p class="muted">One combined BUY-only strategy with two alternative entry setups · 5-minute and 15-minute charts · Completed candles only.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

c1, c2, c3 = st.columns(3)
c1.metric("Market", "NSE EQ")
c2.metric("Trend indicators", "EMA 9 / EMA 20")
c3.metric("Intraday anchor", "Session VWAP")

date_col, timeframe_col = st.columns([1, 1.5])
with date_col:
    selected_date = st.date_input(
        "Trading date",
        value=today,
        min_value=earliest_date,
        max_value=today,
        help="Yahoo Finance 5m and 15m candles have a limited historical lookback. The scan uses only candles up to this date.",
    )
with timeframe_col:
    selected_timeframes = st.multiselect(
        "Timeframes to scan",
        options=TIMEFRAMES,
        default=TIMEFRAMES,
        help="The scanner evaluates each selected timeframe independently. It does not require a 15m signal to confirm a 5m signal.",
    )

strategy_col, universe_col = st.columns([1, 1.4])
with strategy_col:
    selected_strategies = STRATEGIES
    st.text_input(
        "Active strategy",
        value=COMBINED_STRATEGY,
        disabled=True,
    )
    st.caption("Both entry setups are active. Either setup can generate a BUY signal.")
with universe_col:
    universe_upload = st.file_uploader(
        "Upload NSE equity universe CSV (optional)",
        type=["csv"],
        help="The committed equity_l.csv file is used when no upload is selected.",
    )
    st.caption(
        f"Default universe: {settings.get('watchlist_file', 'equity_l.csv')} · "
        "EQ-series filtering is applied when SERIES is present."
    )

minimum_daily_volume = int(float(settings.get("min_daily_volume", "20000")))

st.caption(
    f"Selected session: {selected_date.strftime('%d %B %Y')} · "
    "EMA 9 and EMA 20 are calculated on the selected chart timeframe. "
    f"Minimum cumulative session volume: {minimum_daily_volume:,} shares. "
    "VWAP resets at the start of each NSE trading session."
)

if selected_date == today and now_local.time() < time(9, 20):
    st.warning("Very few completed intraday candles may be available before 9:20 AM IST.")

with st.expander("Combined strategy · Setup A — VWAP Pullback Continuation"):
    st.markdown(
        """
        **BUY setup**
        1. EMA 9 is above EMA 20, EMA 20 is rising, and the latest close is above VWAP.
        2. The previous candle pulls back into the VWAP area: its low reaches within 0.20 ATR above VWAP or penetrates no more than 0.50 ATR below it.
        3. The latest completed candle is bullish, closes above the pullback candle high, EMA 9 and VWAP, and its volume is at least the previous 20-bar average.

        The trigger is the close of the confirmation candle. A wick touch alone does not generate a signal.
        """
    )

with st.expander("Combined strategy · Setup B — Impulse and Consolidation Breakout"):
    st.markdown(
        """
        **BUY setup**
        1. EMA 9 is above EMA 20 and price is above VWAP.
        2. Find a bullish impulse candle with body at least 60% of its range, body at least 0.8 × ATR(14), and volume at least 1.2 × the previous 20-bar average.
        3. The impulse is followed by 1–5 consolidation candles. Each consolidation candle has body no more than 50% of its range and range no more than 75% of the impulse range. Every consolidation candle must CLOSE at or above the 38.2% retracement level calculated from the impulse candle's Open-to-Close body. A wick may dip below this level if the candle closes back above it. Each consolidation high must remain below the impulse high.
        4. The latest completed candle must be bullish, have a real body at least 50% of its range, and close above the consolidation high, EMA 9 and VWAP, with volume at least 1.2 × the previous 20-bar average.

        Consolidation candles may be bullish or bearish and must be from the same trading session as the impulse and breakout. The breakout candle must close beyond the consolidation boundary; an intrabar wick break is not enough.
        """
    )

with st.expander("Indicator and data rules"):
    st.markdown(
        """
        - EMA 9 and EMA 20 use closing prices from the selected timeframe.
        - VWAP uses typical price × volume and resets at each trading session.
        - ATR(14) is used to size the impulse and VWAP pullback zone.
        - Relative volume compares the current candle with the average volume of the preceding 20 candles.
        - The selected trading session's cumulative traded volume must also meet the Global Settings minimum daily volume (default 20,000 shares).
        - Either Setup A or Setup B can trigger the combined BUY strategy; if both trigger on the same candle, one combined result is shown.
        - The current unfinished candle is excluded. Only completed 5m/15m candles can trigger a signal.
        - BUY setups only are scanned. SELL and short conditions are ignored.
        """
    )

run_scan = st.button(
    f"Scan intraday · {selected_date.strftime('%d %b %Y')}",
    type="primary",
    use_container_width=True,
    disabled=(not selected_timeframes),
)

if run_scan:
    started_at = datetime.now(INDIA_TZ).isoformat(timespec="seconds")
    progress = st.progress(0, text="Loading NSE equity universe...")
    progress_text = st.empty()
    all_matches: list[dict[str, object]] = []
    all_stats: dict[str, dict[str, object]] = {}
    saved_total = 0

    try:
        universe_source = (
            universe_upload
            if universe_upload is not None
            else settings.get("watchlist_file", "equity_l.csv")
        )
        symbols, universe_warning = load_intraday_universe(
            universe_source,
            eq_series_only=settings.get("eq_series_only", "true").lower() == "true",
        )
        if universe_warning:
            st.warning(universe_warning)

        minimum_price = float(settings.get("min_price", "150"))
        maximum_price = float(settings.get("max_price", "3000"))
        minimum_daily_volume = int(float(settings.get("min_daily_volume", "20000")))
        progress_text.info(
            f"Loaded {len(symbols):,} EQ stocks. Scanning {len(selected_timeframes)} timeframe(s) with the combined strategy and a {minimum_daily_volume:,}-share session-volume minimum..."
        )

        for timeframe_index, timeframe in enumerate(selected_timeframes):
            def update_progress(completed: int, total: int, item: str) -> None:
                local_fraction = completed / total if total else 1.0
                fraction = (timeframe_index + local_fraction) / len(selected_timeframes)
                progress.progress(
                    fraction,
                    text=f"{timeframe}: {completed:,} / {total:,} symbols processed",
                )
                if item.startswith("Downloading "):
                    progress_text.caption(item)
                else:
                    progress_text.caption(f"{timeframe} · Processed {item}")

            matches, stats = scan_intraday_universe(
                symbols,
                selected_date,
                timeframe=timeframe,
                enabled_strategies=selected_strategies,
                min_price=minimum_price,
                max_price=maximum_price,
                min_daily_volume=minimum_daily_volume,
                progress_callback=update_progress,
                now=now_local,
            )
            all_matches.extend(matches)
            all_stats[timeframe] = stats

            completed_at = datetime.now(INDIA_TZ).isoformat(timespec="seconds")
            status = "COMPLETED_WITH_ERRORS" if stats["counts"]["data_error"] else "COMPLETED"
            record_intraday_scan_run(
                selected_date=selected_date.isoformat(),
                timeframe=timeframe,
                started_at=started_at,
                completed_at=completed_at,
                status=status,
                symbols_scanned=int(stats["symbols_scanned"]),
                matches_found=int(stats["matches_found"]),
                message=(
                    "Strategies: "
                    + ", ".join(selected_strategies)
                    + f". Data errors: {stats['counts']['data_error']}"
                ),
            )
            saved_total += save_intraday_scan_signals(
                matches,
                selected_date.isoformat(),
            )

        st.session_state["intraday_matches"] = all_matches
        st.session_state["intraday_stats"] = all_stats
        st.session_state["intraday_date"] = selected_date.isoformat()
        st.session_state["intraday_saved"] = saved_total
        st.session_state["intraday_timeframes"] = list(selected_timeframes)
        st.session_state["intraday_strategies"] = list(selected_strategies)
        progress.progress(1.0, text="Intraday scan completed")
        progress_text.success(
            f"Completed: {len(all_matches)} signals from {len(symbols):,} EQ stocks across {', '.join(selected_timeframes)}."
        )
    except FileNotFoundError as exc:
        progress.empty()
        progress_text.error(str(exc))
    except Exception as exc:
        progress.empty()
        progress_text.error(f"Intraday scanner failed: {exc}")

if st.session_state.get("intraday_date") == selected_date.isoformat():
    matches = st.session_state.get("intraday_matches", [])
    stats_by_timeframe = st.session_state.get("intraday_stats", {})

    st.write("")
    st.subheader(f"Intraday signals · {selected_date.strftime('%d %B %Y')}")
    m1, m2, m3 = st.columns(3)
    m1.metric("Timeframes scanned", len(stats_by_timeframe))
    m2.metric("Signals found", len(matches))
    m3.metric("New signals saved", st.session_state.get("intraday_saved", 0))

    if matches:
        columns = [
            "Symbol",
            "Strategy",
            "Setup",
            "Timeframe",
            "Side",
            "Candle Time",
            "Entry",
            "Session Volume",
            "EMA9",
            "EMA20",
            "VWAP",
            "Volume Ratio",
            "Impulse 38.2% Body Level",
            "Reason",
        ]
        results = pd.DataFrame(
            [{column: row.get(column) for column in columns} for row in matches]
        )
        st.dataframe(
            results,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Entry": st.column_config.NumberColumn(format="₹%.2f"),
                "Session Volume": st.column_config.NumberColumn(format="%d"),
                "EMA9": st.column_config.NumberColumn(format="₹%.3f"),
                "EMA20": st.column_config.NumberColumn(format="₹%.3f"),
                "VWAP": st.column_config.NumberColumn(format="₹%.3f"),
                "Volume Ratio": st.column_config.NumberColumn(format="%.2fx"),
            },
        )
    else:
        st.info(
            "No completed candle triggered the selected strategies on this date. Check the diagnostics below before changing the strategy rules."
        )

    for timeframe, stats in stats_by_timeframe.items():
        with st.expander(f"{timeframe} scan diagnostics"):
            counts = stats.get("counts", {})
            st.write(
                {
                    "Universe": stats.get("symbols_total", 0),
                    "Symbols scanned": stats.get("symbols_scanned", 0),
                    "Matches": stats.get("matches_found", 0),
                    "No intraday data": counts.get("no_data", 0),
                    "No selected session": counts.get("no_selected_session", 0),
                    "No completed candles": counts.get("no_completed_bars", 0),
                    "Indicators not ready": counts.get("indicators_not_ready", 0),
                    "Indicator errors": counts.get("indicator_error", 0),
                    "Volume filter rejected": counts.get("volume_filter", 0),
                    "Price filter rejected": counts.get("price_filter", 0),
                    "No strategy signal": counts.get("no_signal", 0),
                    "Data errors": counts.get("data_error", 0),
                }
            )
            for error in stats.get("errors", []):
                st.text(error)

    st.caption(
        "Signals are generated only at completed candle closes. They are scanner detections, not guaranteed entries or profitability claims."
    )
else:
    st.info(
        "Select the trading date and timeframes, then start the combined scan. The existing Day Candle Scanner remains separate."
    )
