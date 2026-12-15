from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from markets.nse.intraday_backtester import run_intraday_backtest
from markets.nse.intraday_scanner import load_intraday_universe
from markets.nse.intraday_strategies import (
    BREAKOUT_STRATEGY,
    COMBINED_STRATEGY,
    VWAP_STRATEGY,
)
from utils.database import get_settings, init_db
from utils.ui import apply_global_styles, page_header

TIMEFRAMES = ["5m", "15m"]

init_db()
apply_global_styles()
settings = get_settings()

today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
latest_completed_date = today - timedelta(days=1)
earliest_date = today - timedelta(days=49)
default_date = latest_completed_date

page_header(
    "Intraday Historical Backtest",
    "Choose the combined BUY strategy or test either entry setup independently on historical NSE intraday candles.",
    "HISTORICAL BACKTEST",
)

st.info(
    "Choose one completed trading date. Yahoo Finance intraday history is limited; the backtester automatically downloads 10 calendar days before your selected date to warm up EMA, ATR and relative-volume calculations."
)

strategy_options = [COMBINED_STRATEGY, VWAP_STRATEGY, BREAKOUT_STRATEGY]
strategy_labels = {
    COMBINED_STRATEGY: "Combined — VWAP Pullback OR Impulse Breakout",
    VWAP_STRATEGY: "VWAP Pullback Continuation only",
    BREAKOUT_STRATEGY: "Impulse & Consolidation Breakout only",
}
strategy_descriptions = {
    COMBINED_STRATEGY: "A BUY can come from either setup. If both trigger on the same candle, it counts as one combined signal.",
    VWAP_STRATEGY: "Only VWAP Pullback Continuation signals are tested. Impulse Breakout signals are ignored.",
    BREAKOUT_STRATEGY: "Only Impulse & Consolidation Breakout signals are tested, including the impulse-body 38.2% consolidation-close rule. VWAP Pullback signals are ignored.",
}
strategy_file_tags = {
    COMBINED_STRATEGY: "combined",
    VWAP_STRATEGY: "vwap_pullback",
    BREAKOUT_STRATEGY: "impulse_breakout",
}
selected_strategy = st.selectbox(
    "Strategy to test",
    options=strategy_options,
    index=0,
    format_func=lambda value: strategy_labels[value],
    help="Choose which signal engine the historical backtest should evaluate.",
)
st.caption(strategy_descriptions[selected_strategy])

with st.expander("Backtest execution assumptions", expanded=True):
    st.markdown(
        """
        - **Signal:** only the strategy selected above is evaluated, after a 5m/15m candle has closed. The Combined option uses VWAP OR Impulse Breakout; the individual options test only their named setup.
        - **Entry:** next candle OPEN. This avoids assuming an entry at the already-closed signal candle.
        - **Exit:** last available candle CLOSE of the same trading session. No overnight positions are held.
        - **Frequency:** maximum one completed trade per symbol per trading session.
        - **Volume gate:** cumulative session volume must already be at least the Global Settings threshold (default 20,000 shares) at the signal candle.
        - **Position size:** whole shares sized from the selected rupee capital per trade.
        - **Costs:** estimated round-trip charges and per-side slippage are editable. They are assumptions, not a broker contract-note calculation.
        - **No stop-loss or target** is added because neither is part of the current strategy rules.
        """
    )

try:
    symbols, universe_warning = load_intraday_universe(
        settings.get("watchlist_file", "equity_l.csv"),
        eq_series_only=settings.get("eq_series_only", "true").lower() == "true",
    )
except Exception as exc:
    symbols = []
    universe_warning = str(exc)

if universe_warning:
    st.warning(universe_warning)

date_col, timeframe_col = st.columns([1.5, 1])
with date_col:
    selected_date = st.date_input(
        "Trading date",
        value=default_date,
        min_value=earliest_date,
        max_value=latest_completed_date,
        help="Choose one completed NSE trading session. The backtester uses only this date for signals and trades.",
    )
with timeframe_col:
    timeframe = st.selectbox("Chart timeframe", options=TIMEFRAMES, index=0)

start_date = selected_date
end_date = selected_date

symbol_col, capital_col = st.columns([2, 1])
with symbol_col:
    test_all_eq = st.checkbox(
        f"Test all NSE EQ stocks ({len(symbols):,} symbols)",
        value=True,
        disabled=not symbols,
        help="When enabled, every EQ-series symbol from the configured equity_l.csv universe is tested. Downloads are processed in 50-symbol batches.",
    )
    if test_all_eq:
        selected_symbols = list(symbols)
        st.caption(
            f"All {len(selected_symbols):,} NSE EQ stocks selected. "
            "Yahoo requests will run in batches of 50 symbols."
        )
    else:
        selected_symbols = st.multiselect(
            "Choose NSE EQ stocks",
            options=symbols,
            default=[],
            help="Turn off the all-stocks option to run a smaller custom universe.",
        )
    if not symbols:
        st.error("No NSE EQ symbols were loaded. Check the equity_l.csv file and Global Settings.")

with capital_col:
    capital_per_trade = st.number_input(
        "Capital per trade (₹)",
        min_value=1000.0,
        max_value=10000000.0,
        value=20000.0,
        step=5000.0,
    )

cost_col1, cost_col2, cost_col3 = st.columns(3)
with cost_col1:
    minimum_session_volume = int(float(settings.get("min_daily_volume", "20000")))
    st.metric("Minimum session volume", f"{minimum_session_volume:,}")
with cost_col2:
    charges_bps = st.number_input(
        "Estimated charges (bps, round trip)",
        min_value=0.0,
        max_value=100.0,
        value=6.0,
        step=0.5,
        help="Applied to entry plus exit turnover. Adjust to your actual broker charges.",
    )
with cost_col3:
    slippage_bps = st.number_input(
        "Slippage (bps per side)",
        min_value=0.0,
        max_value=100.0,
        value=5.0,
        step=0.5,
        help="Applied adversely to both entry and exit turnover.",
    )

min_price = float(settings.get("min_price", "150"))
max_price = float(settings.get("max_price", "3000"))
st.caption(
    f"Selected date: {selected_date.strftime('%d %B %Y')} · "
    f"Global price filter: ₹{min_price:,.2f}–₹{max_price:,.2f} · "
    f"Minimum session volume: {minimum_session_volume:,} shares · "
    "Same rules as the live Intraday Strategy Scanner."
)

date_valid = (
    isinstance(selected_date, date)
    and earliest_date <= selected_date <= latest_completed_date
)
symbol_valid = len(selected_symbols) > 0

run_backtest = st.button(
    "Run historical backtest",
    type="primary",
    use_container_width=True,
    disabled=not (date_valid and symbol_valid),
)

if not selected_symbols:
    st.caption("Select all NSE EQ stocks or choose a custom list to enable the backtest.")

if run_backtest:
    # Clear prior output first so a failed/new run cannot leave old strategy
    # results visible under the newly selected strategy.
    st.session_state.pop("historical_backtest_trades", None)
    st.session_state.pop("historical_backtest_stats", None)
    st.session_state.pop("historical_backtest_key", None)

    progress = st.progress(0, text="Preparing historical backtest...")
    progress_text = st.empty()

    def update_progress(completed: int, total: int, item: str) -> None:
        progress.progress(
            completed / total if total else 1.0,
            text=f"Processed {completed:,} / {total:,} symbols",
        )
        if item.startswith("Downloading "):
            progress_text.caption(item)
        else:
            progress_text.caption(f"Processed {item}")

    try:
        trades, stats = run_intraday_backtest(
            selected_symbols,
            start_date,
            end_date,
            timeframe=timeframe,
            minimum_session_volume=minimum_session_volume,
            min_price=min_price,
            max_price=max_price,
            capital_per_trade=capital_per_trade,
            charges_bps_round_trip=charges_bps,
            slippage_bps_per_side=slippage_bps,
            progress_callback=update_progress,
            selected_strategy=selected_strategy,
        )
        if stats.get("selected_strategy") != selected_strategy:
            raise RuntimeError(
                "Backtest engine returned results for a different strategy than the picker selection."
            )
        st.session_state["historical_backtest_trades"] = trades
        st.session_state["historical_backtest_stats"] = stats
        st.session_state["historical_backtest_key"] = (
            selected_date.isoformat(),
            timeframe,
            selected_strategy,
            tuple(selected_symbols),
        )
        progress.progress(1.0, text="Backtest completed")
        progress_text.success(
            f"Completed {stats['symbols_processed']:,} of {stats['symbols_total']:,} selected EQ stocks · {len(trades):,} trades."
        )
    except Exception as exc:
        progress.empty()
        progress_text.error(f"Historical backtest failed: {exc}")

result_key = (
    selected_date.isoformat() if isinstance(selected_date, date) else "",
    timeframe,
    selected_strategy,
    tuple(selected_symbols),
)
if st.session_state.get("historical_backtest_key") == result_key:
    trades = st.session_state.get("historical_backtest_trades", [])
    stats = st.session_state.get("historical_backtest_stats", {})
    trade_frame = pd.DataFrame(trades)

    st.divider()
    st.subheader(f"Backtest results · {strategy_labels[selected_strategy]}")
    st.caption(
        f"Every trade below was generated using: {strategy_labels[selected_strategy]}. "
        "The Setup column shows which entry pattern triggered the trade."
    )

    if not trade_frame.empty:
        trade_frame = trade_frame.sort_values(["Exit Time", "Symbol"]).reset_index(drop=True)
        gross_pnl = float(trade_frame["Gross P&L"].sum())
        charges_total = float(trade_frame["Charges"].sum())
        slippage_total = float(trade_frame["Slippage"].sum())
        net_pnl = float(trade_frame["Net P&L"].sum())
        wins = int((trade_frame["Net P&L"] > 0).sum())
        losses = int((trade_frame["Net P&L"] < 0).sum())
        win_rate = wins / len(trade_frame) * 100.0
        deployed_capital = float(
            (trade_frame["Entry"] * trade_frame["Quantity"]).sum()
        )
        net_return = net_pnl / deployed_capital * 100.0 if deployed_capital else 0.0
        positive_net = float(trade_frame.loc[trade_frame["Net P&L"] > 0, "Net P&L"].sum())
        negative_net = abs(float(trade_frame.loc[trade_frame["Net P&L"] < 0, "Net P&L"].sum()))
        profit_factor = positive_net / negative_net if negative_net else None

        equity = trade_frame["Net P&L"].cumsum()
        drawdown = equity - equity.cummax()
        max_drawdown = float(drawdown.min()) if len(drawdown) else 0.0

        metrics = st.columns(4)
        metrics[0].metric("Trades", f"{len(trade_frame):,}")
        metrics[1].metric("Win rate", f"{win_rate:.1f}%")
        metrics[2].metric("Net P&L", f"₹{net_pnl:,.2f}")
        metrics[3].metric("Net return on deployed capital", f"{net_return:.2f}%")

        metrics2 = st.columns(4)
        metrics2[0].metric("Gross P&L", f"₹{gross_pnl:,.2f}")
        metrics2[1].metric("Charges", f"₹{charges_total:,.2f}")
        metrics2[2].metric("Slippage", f"₹{slippage_total:,.2f}")
        metrics2[3].metric(
            "Profit factor",
            f"{profit_factor:.2f}" if profit_factor is not None else "—",
        )

        st.caption(
            f"Winners: {wins:,} · Losers: {losses:,} · "
            f"Maximum trade-sequence drawdown: ₹{max_drawdown:,.2f} · "
            f"Capital deployed across trades: ₹{deployed_capital:,.2f}"
        )

        chart_frame = pd.DataFrame(
            {
                "Trade": [f"Trade {index + 1}" for index in range(len(trade_frame))],
                "Cumulative net P&L (₹)": trade_frame["Net P&L"].cumsum().values,
            }
        ).set_index("Trade")
        st.subheader("Cumulative net P&L")
        st.line_chart(chart_frame, use_container_width=True)

        st.subheader("Trade log")
        visible_columns = [
            "Symbol", "Date", "Timeframe", "Selected Strategy", "Setup", "Signal Time",
            "Entry Time", "Entry", "Exit Time", "Exit", "Quantity",
            "Session Volume at Signal", "Volume Ratio", "Gross P&L",
            "Charges", "Slippage", "Net P&L", "Net Return %",
        ]
        st.dataframe(
            trade_frame[visible_columns],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Entry": st.column_config.NumberColumn(format="₹%.2f"),
                "Exit": st.column_config.NumberColumn(format="₹%.2f"),
                "Signal Close": st.column_config.NumberColumn(format="₹%.2f"),
                "Gross P&L": st.column_config.NumberColumn(format="₹%.2f"),
                "Charges": st.column_config.NumberColumn(format="₹%.2f"),
                "Slippage": st.column_config.NumberColumn(format="₹%.2f"),
                "Net P&L": st.column_config.NumberColumn(format="₹%.2f"),
                "Net Return %": st.column_config.NumberColumn(format="%.3f%%"),
                "Session Volume at Signal": st.column_config.NumberColumn(format="%d"),
            },
        )
        st.download_button(
            "Download trade log CSV",
            data=trade_frame.to_csv(index=False).encode("utf-8"),
            file_name=f"{strategy_file_tags[selected_strategy]}_backtest_{selected_date}_{timeframe}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    else:
        st.warning("No trades were generated for this selection. Review the diagnostics before changing the strategy.")

    counts = stats.get("counts", {})
    with st.expander("Backtest diagnostics", expanded=True):
        st.write(
            {
                "Selected strategy": stats.get("selected_strategy", selected_strategy),
                "Symbols selected": stats.get("symbols_total", 0),
                "Symbols processed": stats.get("symbols_processed", 0),
                "Signals detected": counts.get("signals_detected", 0),
                "Trades executed": stats.get("trades", 0),
                "Sessions below 20k/configured volume": counts.get("low_volume_sessions", 0),
                "Price-filter rejections": counts.get("price_rejections", 0),
                "Signals without a same-session entry bar": counts.get("no_entry_bar", 0),
                "Untradable position size": counts.get("untradable", 0),
                "No candles on selected date": counts.get("no_session_data", 0),
                "Yahoo data errors": counts.get("data_error", 0),
                "No Yahoo data": counts.get("no_data", 0),
            }
        )
        for error in stats.get("errors", []):
            st.text(error)
elif st.session_state.get("historical_backtest_trades") is None:
    st.info(
        f"Choose one trading date and timeframe. All {len(symbols):,} NSE EQ stocks are selected by default; "
        "you can switch to a custom stock list before running."
    )
