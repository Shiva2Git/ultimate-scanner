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
TIMEFRAMES = ["1D", "1h", "15m", "5m"]
STRATEGIES = [COMBINED_STRATEGY]
SCAN_MODES = [
    "Impulse Pattern Watchlist — forming + breakout",
    "Combined BUY Signals — VWAP OR Impulse breakout",
]

init_db()
apply_global_styles()
settings = get_settings()
now_local = datetime.now(INDIA_TZ)
today = now_local.date()
earliest_date = today - timedelta(days=49)

page_header(
    "NSE Pattern Scanner",
    "Find bullish impulse-and-consolidation bases while they are forming, or detect their confirmed breakout on daily and intraday charts.",
    "PATTERN SCANNER",
)

st.markdown(
    """
    <div class="panel">
      <p><span class="eyebrow">BULLISH IMPULSE → HIGH-LEVEL BASE</span></p>
      <h4 style="margin:8px 0 5px">EMA 9 · EMA 20 · ATR(14) · Relative Volume</h4>
      <p class="muted">Scan for a strong bullish impulse followed by a tight 1–5 candle consolidation, then track the confirmed breakout · 1D, 1H, 15m and 5m.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

c1, c2, c3 = st.columns(3)
c1.metric("Market", "NSE EQ")
c2.metric("Trend indicators", "EMA 9 / EMA 20")
c3.metric("Pattern stages", "FORMING / BREAKOUT")

date_col, timeframe_col = st.columns([1, 1.5])
with date_col:
    selected_date = st.date_input(
        "Trading date",
        value=today,
        min_value=earliest_date,
        max_value=today,
        help="Choose the data cutoff date. 5m and 15m have shorter Yahoo history; 1H and 1D use their own candle download paths. Only completed candles up to this date are scanned.",
    )
with timeframe_col:
    selected_timeframes = st.multiselect(
        "Timeframes to scan",
        options=TIMEFRAMES,
        default=["5m", "15m"],
        help="Select any combination of 1D, 1H, 15m and 5m. Each timeframe is evaluated independently.",
    )

mode_col, universe_col = st.columns([1, 1.4])
with mode_col:
    scan_mode = st.selectbox(
        "Scan mode",
        options=SCAN_MODES,
        index=0,
        help="Watchlist mode returns stocks whose impulse/base is still forming plus confirmed breakouts. Combined BUY mode keeps your existing VWAP OR Impulse entry signals.",
    )
    pattern_watchlist = scan_mode == SCAN_MODES[0]
    selected_strategies = [] if pattern_watchlist else STRATEGIES
    if pattern_watchlist:
        st.caption("Returns FORMING watchlist candidates and BREAKOUT confirmations. A FORMING row is not a BUY entry.")
    else:
        st.caption("Runs your existing combined BUY strategy. VWAP pullback is available on intraday charts; the impulse breakout path also supports 1D.")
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
    f"Data as of: {selected_date.strftime('%d %B %Y')} · "
    "EMA 9 and EMA 20 are calculated on each selected timeframe. "
    f"Minimum volume filter: {minimum_daily_volume:,} shares. "
    "For 1D this is the completed daily candle volume; for intraday charts it is cumulative session volume."
)

if selected_date == today and now_local.time() < time(9, 20) and any(tf != "1D" for tf in selected_timeframes):
    st.warning("Very few completed intraday candles may be available before 9:20 AM IST.")
if selected_date == today and now_local.time() < time(15, 30) and "1D" in selected_timeframes:
    st.info("The 1D scan ignores today's unfinished daily candle and uses the latest completed daily candle.")

if not pattern_watchlist:
    with st.expander("Combined strategy · Setup A — VWAP Pullback Continuation"):
        st.markdown(
            """
            **BUY setup — intraday only**
            1. EMA 9 is above EMA 20, EMA 20 is rising, and the latest close is above VWAP.
            2. The previous candle pulls back into the VWAP area: its low reaches within 0.20 ATR above VWAP or penetrates no more than 0.50 ATR below it.
            3. The latest completed candle is bullish, closes above the pullback candle high, EMA 9 and VWAP, and its volume is at least the previous 20-bar average.

            The trigger is the close of the confirmation candle. A wick touch alone does not generate a signal.
            """
        )

with st.expander("Impulse & Consolidation pattern rules"):
    st.markdown(
        """
        **Multi-candle flag (additional detection path)**
        - 3–10 impulse candles, at least 60% bullish, net advance at least 2 ATR.
        - 2–8 tight base candles, closes above the 38.2% retracement and EMA20.
        - Breakout must close above both impulse and base highs.

        **Original single-candle impulse (fallback)**
        - Bullish candle with real body at least 60% of its full high-low range.
        - Body at least 0.8 × ATR(14).
        - Impulse volume at least 1.2 × the previous 20 candles' average volume.

        **Consolidation base**
        - 1–5 completed candles after the impulse.
        - Each candle body no more than 50% of its range; each range no more than 75% of the impulse range.
        - Every consolidation candle must CLOSE at or above the 38.2% retracement of the impulse candle's Open-to-Close body. A wick may penetrate below if its close holds above.
        - Every consolidation high remains at or below the impulse high; a retest is allowed, but a move above the impulse high is not part of the base.
        - Trend must remain bullish: EMA 9 > EMA 20 and price above EMA 9. For intraday charts, price must also be above session VWAP. For 1D, VWAP is not used.

        **Breakout**
        - Latest completed candle is bullish, body at least 50% of its range.
        - It closes above the consolidation high and EMA 9; intraday breakout also closes above VWAP.
        - Breakout volume at least 1.2 × the previous 20 candles' average.
        - Watchlist mode shows FORMING bases before breakout and BREAKOUT after confirmation.
        """
    )

with st.expander("Indicator and data rules"):
    st.markdown(
        """
        - EMA 9, EMA 20, ATR(14) and relative volume use the selected candle timeframe.
        - Relative volume compares each candle with the average volume of the preceding 20 candles.
        - Session VWAP is calculated on 5m, 15m and 1H data; daily pattern checks do not use VWAP.
        - The Global Settings volume threshold applies to the completed daily candle on 1D and cumulative session volume on intraday charts.
        - 1D, 1H, 15m and 5m are scanned independently; one timeframe does not require confirmation from another.
        - Only completed candles are evaluated. The current unfinished intraday candle and today's unfinished daily candle are excluded.
        - Watchlist mode distinguishes FORMING patterns (not an entry signal) from confirmed BREAKOUTs. Combined BUY mode preserves the existing VWAP OR Impulse setup.
        """
    )

run_scan = st.button(
    f"Scan NSE patterns · {selected_date.strftime('%d %b %Y')}",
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
            f"Loaded {len(symbols):,} EQ stocks. Scanning {len(selected_timeframes)} timeframe(s) in {scan_mode} mode with a {minimum_daily_volume:,}-share volume filter..."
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
                pattern_watchlist=pattern_watchlist,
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
                    f"Mode: {scan_mode}. "
                    + "Strategies: "
                    + (", ".join(selected_strategies) if selected_strategies else "Impulse pattern watchlist")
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
        st.session_state["intraday_scan_mode"] = scan_mode
        st.session_state["intraday_result_key"] = (
            selected_date.isoformat(),
            scan_mode,
            tuple(selected_timeframes),
        )
        st.session_state["intraday_saved"] = saved_total
        st.session_state["intraday_timeframes"] = list(selected_timeframes)
        st.session_state["intraday_strategies"] = list(selected_strategies)
        progress.progress(1.0, text="Intraday scan completed")
        progress_text.success(
            f"Completed: {len(all_matches)} pattern results from {len(symbols):,} EQ stocks across {', '.join(selected_timeframes)}."
        )
    except FileNotFoundError as exc:
        progress.empty()
        progress_text.error(str(exc))
    except Exception as exc:
        progress.empty()
        progress_text.error(f"Intraday scanner failed: {exc}")

current_result_key = (
    selected_date.isoformat(),
    scan_mode,
    tuple(selected_timeframes),
)
if st.session_state.get("intraday_result_key") == current_result_key:
    matches = st.session_state.get("intraday_matches", [])
    stats_by_timeframe = st.session_state.get("intraday_stats", {})

    st.write("")
    result_heading = "Impulse pattern watchlist" if pattern_watchlist else "Combined BUY signals"
    st.subheader(f"{result_heading} · {selected_date.strftime('%d %B %Y')}")
    m1, m2, m3 = st.columns(3)
    m1.metric("Timeframes scanned", len(stats_by_timeframe))
    m2.metric("Patterns found" if pattern_watchlist else "Signals found", len(matches))
    m3.metric("New records saved", st.session_state.get("intraday_saved", 0))

    if matches:
        columns = [
            "Symbol",
            "Pattern Status",
            "Strategy",
            "Setup",
            "Timeframe",
            "Side",
            "Candle Time",
            "Entry",
            "Impulse Bars",
            "Consolidation Bars",
            "Consolidation Low",
            "Breakout Level",
            "Impulse 38.2% Body Level",
            "Session Volume",
            "EMA9",
            "EMA20",
            "VWAP",
            "Volume Ratio",
            "Reason",
        ]
        results = pd.DataFrame(
            [{column: row.get(column) for column in columns} for row in matches]
        )
        if pattern_watchlist:
            results = results.rename(columns={"Entry": "Last Close"})
        st.dataframe(
            results,
            use_container_width=True,
            hide_index=True,
            column_config={
                ("Last Close" if pattern_watchlist else "Entry"): st.column_config.NumberColumn(format="₹%.2f"),
                "Breakout Level": st.column_config.NumberColumn(format="₹%.3f"),
                "Impulse 38.2% Body Level": st.column_config.NumberColumn(format="₹%.3f"),
                "Session Volume": st.column_config.NumberColumn(format="%d"),
                "EMA9": st.column_config.NumberColumn(format="₹%.3f"),
                "EMA20": st.column_config.NumberColumn(format="₹%.3f"),
                "VWAP": st.column_config.NumberColumn(format="₹%.3f"),
                "Volume Ratio": st.column_config.NumberColumn(format="%.2fx"),
            },
        )
        st.download_button(
            "Download pattern list CSV" if pattern_watchlist else "Download signal list CSV",
            data=results.to_csv(index=False).encode("utf-8"),
            file_name=f"nse_pattern_list_{selected_date}_{'-'.join(selected_timeframes)}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    else:
        st.info(
            "No matching impulse/base or BUY setup was found on this date. Review the diagnostics and confirm that the selected timeframes have sufficient completed candles."
        )

    for timeframe, stats in stats_by_timeframe.items():
        with st.expander(f"{timeframe} scan diagnostics"):
            counts = stats.get("counts", {})
            st.write(
                {
                    "Universe": stats.get("symbols_total", 0),
                    "Symbols scanned": stats.get("symbols_scanned", 0),
                    "Matches": stats.get("matches_found", 0),
                    "No Yahoo data": counts.get("no_data", 0),
                    "No selected session": counts.get("no_selected_session", 0),
                    "No completed candles": counts.get("no_completed_bars", 0),
                    "Indicators not ready": counts.get("indicators_not_ready", 0),
                    "Indicator errors": counts.get("indicator_error", 0),
                    "Volume filter rejected": counts.get("volume_filter", 0),
                    "Price filter rejected": counts.get("price_filter", 0),
                    "No matching pattern/signal": counts.get("no_signal", 0),
                    "Data errors": counts.get("data_error", 0),
                }
            )
            for error in stats.get("errors", []):
                st.text(error)

    st.caption(
        "FORMING means a bullish base is present but has not confirmed a breakout. BREAKOUT means the latest completed candle closed above the base high. These are scanner detections, not guaranteed entries or profitability claims."
    )
else:
    st.info(
        "Choose a scan mode and one or more timeframes, then scan the NSE EQ universe. The existing Day Candle Scanner remains separate."
    )
