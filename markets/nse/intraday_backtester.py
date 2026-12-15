from __future__ import annotations

from datetime import date, datetime, timedelta
from math import floor
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

from markets.nse.intraday_data_provider import fetch_intraday_ohlcv_batch
from markets.nse.intraday_indicators import add_intraday_indicators
from markets.nse.intraday_strategies import (
    BREAKOUT_STRATEGY,
    COMBINED_STRATEGY,
    VWAP_STRATEGY,
    evaluate_intraday_strategies,
)

INDIA_TZ = ZoneInfo("Asia/Kolkata")
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15}
WARMUP_DAYS = 10


def _local_now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(INDIA_TZ)
    if value.tzinfo is None:
        return value.replace(tzinfo=INDIA_TZ)
    return value.astimezone(INDIA_TZ)


def simulate_symbol_trades(
    candles: pd.DataFrame,
    symbol: str,
    *,
    timeframe: str,
    start_date: date,
    end_date: date,
    minimum_session_volume: int,
    min_price: float,
    max_price: float,
    capital_per_trade: float,
    charges_bps_round_trip: float,
    slippage_bps_per_side: float,
    selected_strategy: str = COMBINED_STRATEGY,
) -> tuple[list[dict[str, object]], dict[str, int]]:
    """Simulate the selected BUY strategy with next-bar entries and same-session exits."""
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError("Timeframe must be 5m or 15m.")
    if selected_strategy not in {COMBINED_STRATEGY, VWAP_STRATEGY, BREAKOUT_STRATEGY}:
        raise ValueError("Select a supported intraday strategy.")
    empty_stats = {
        "signals_detected": 0,
        "low_volume_sessions": 0,
        "price_rejections": 0,
        "no_entry_bar": 0,
        "untradable": 0,
        "no_session_data": 0,
    }
    if candles is None or candles.empty:
        return [], empty_stats

    frame = add_intraday_indicators(candles)
    frame = frame[frame.index.date <= end_date]
    if frame.empty:
        return [], empty_stats

    session_last_index: dict[date, int] = {}
    session_max_volume: dict[date, int] = {}
    for position, timestamp in enumerate(frame.index):
        session = timestamp.date()
        session_last_index[session] = position
        volume_value = pd.to_numeric(frame.iloc[position].get("SESSION_VOLUME", 0), errors="coerce")
        volume = int(volume_value) if pd.notna(volume_value) else 0
        session_max_volume[session] = max(session_max_volume.get(session, 0), volume)

    low_volume_sessions = sum(
        1
        for session, volume in session_max_volume.items()
        if start_date <= session <= end_date and volume < minimum_session_volume
    )

    has_selected_session = any(
        start_date <= session <= end_date for session in session_last_index
    )
    stats = {
        "signals_detected": 0,
        "low_volume_sessions": low_volume_sessions,
        "price_rejections": 0,
        "no_entry_bar": 0,
        "untradable": 0,
        "no_session_data": 0 if has_selected_session else 1,
    }
    if not has_selected_session:
        return [], stats

    trades: list[dict[str, object]] = []
    traded_sessions: set[date] = set()

    # EMA, VWAP, ATR and relative volume are prepared once. A 30-bar tail contains
    # every lookback needed by either strategy and keeps the historical loop bounded.
    for position in range(24, len(frame) - 1):
        signal_time = frame.index[position]
        session = signal_time.date()
        if session < start_date or session > end_date or session in traded_sessions:
            continue

        signal_bar = frame.iloc[position]
        session_volume_value = pd.to_numeric(
            signal_bar.get("SESSION_VOLUME", 0), errors="coerce"
        )
        session_volume = int(session_volume_value) if pd.notna(session_volume_value) else 0
        if session_volume < minimum_session_volume:
            continue

        signal_close = float(signal_bar["Close"])
        lookback = frame.iloc[max(0, position - 29) : position + 1]
        signals = evaluate_intraday_strategies(
            lookback,
            timeframe=timeframe,
            enabled_strategies=[selected_strategy],
        )

        # Enforce the picker selection at the backtest boundary as well as
        # passing it into the detector. This prevents unrelated setup results
        # from entering the report if a caller or stale detector returns them.
        if selected_strategy == COMBINED_STRATEGY:
            signals = [
                signal for signal in signals
                if signal.get("Strategy") == COMBINED_STRATEGY
            ]
        else:
            signals = [
                signal for signal in signals
                if signal.get("Strategy") == selected_strategy
            ]
        if not signals:
            continue

        stats["signals_detected"] += 1
        if not min_price <= signal_close <= max_price:
            stats["price_rejections"] += 1
            continue

        entry_position = position + 1
        if (
            entry_position not in range(len(frame))
            or frame.index[entry_position].date() != session
        ):
            stats["no_entry_bar"] += 1
            continue

        exit_position = session_last_index.get(session)
        if exit_position is None or exit_position < entry_position:
            stats["no_entry_bar"] += 1
            continue

        entry_bar = frame.iloc[entry_position]
        exit_bar = frame.iloc[exit_position]
        entry_price = float(entry_bar["Open"])
        exit_price = float(exit_bar["Close"])
        if entry_price <= 0 or exit_price <= 0:
            stats["untradable"] += 1
            continue

        quantity = floor(capital_per_trade / entry_price)
        if quantity < 1:
            stats["untradable"] += 1
            continue

        entry_turnover = entry_price * quantity
        exit_turnover = exit_price * quantity
        total_turnover = entry_turnover + exit_turnover
        gross_pnl = (exit_price - entry_price) * quantity
        charges = total_turnover * charges_bps_round_trip / 10000.0
        slippage = total_turnover * slippage_bps_per_side / 10000.0
        net_pnl = gross_pnl - charges - slippage
        capital_used = entry_turnover

        for signal in signals:
            setup = signal.get("Setup", signal.get("Strategy", COMBINED_STRATEGY))
            reason = signal.get("Reason", "")
            volume_ratio = signal.get("Volume Ratio")
            break

        trades.append(
            {
                "Symbol": symbol,
                "Date": session.isoformat(),
                "Timeframe": timeframe,
                "Selected Strategy": selected_strategy,
                "Setup": str(setup),
                "Signal Time": signal_time.isoformat(),
                "Signal Close": round(signal_close, 4),
                "Entry Time": frame.index[entry_position].isoformat(),
                "Entry": round(entry_price, 4),
                "Exit Time": frame.index[exit_position].isoformat(),
                "Exit": round(exit_price, 4),
                "Quantity": quantity,
                "Session Volume at Signal": session_volume,
                "Volume Ratio": float(volume_ratio) if volume_ratio is not None else None,
                "Gross P&L": round(gross_pnl, 2),
                "Charges": round(charges, 2),
                "Slippage": round(slippage, 2),
                "Net P&L": round(net_pnl, 2),
                "Net Return %": round(net_pnl / capital_used * 100.0, 4),
                "Reason": str(reason),
            }
        )
        traded_sessions.add(session)

    return trades, stats


def run_intraday_backtest(
    symbols: list[str],
    start_date: date,
    end_date: date,
    *,
    timeframe: str,
    minimum_session_volume: int = 20000,
    min_price: float = 0.0,
    max_price: float = float("inf"),
    capital_per_trade: float = 20000.0,
    charges_bps_round_trip: float = 6.0,
    slippage_bps_per_side: float = 5.0,
    batch_size: int = 50,
    download_threads: int = 4,
    progress_callback: Callable[[int, int, str], None] | None = None,
    selected_strategy: str = COMBINED_STRATEGY,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Download recent Yahoo intraday candles and backtest the selected NSE symbols."""
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError("Timeframe must be 5m or 15m.")
    if start_date > end_date:
        raise ValueError("Backtest start date must not be after the end date.")
    if (end_date - start_date).days > 48:
        raise ValueError("Backtest range cannot exceed 49 calendar dates.")
    if selected_strategy not in {COMBINED_STRATEGY, VWAP_STRATEGY, BREAKOUT_STRATEGY}:
        raise ValueError("Select a supported intraday strategy.")
    if batch_size < 1 or download_threads < 1:
        raise ValueError("Batch size and download threads must be positive.")
    if minimum_session_volume < 0 or capital_per_trade <= 0:
        raise ValueError("Volume threshold must be non-negative and trade capital must be positive.")
    if min_price < 0 or max_price <= min_price:
        raise ValueError("Invalid price filter.")
    if charges_bps_round_trip < 0 or slippage_bps_per_side < 0:
        raise ValueError("Costs and slippage cannot be negative.")

    clean_symbols = list(dict.fromkeys(str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()))
    if not clean_symbols:
        raise ValueError("Select at least one NSE symbol.")

    start_fetch = start_date - timedelta(days=WARMUP_DAYS)
    end_fetch = end_date + timedelta(days=1)
    matches: list[dict[str, object]] = []
    errors: list[str] = []
    totals = {
        "no_data": 0,
        "no_session_data": 0,
        "data_error": 0,
        "signals_detected": 0,
        "low_volume_sessions": 0,
        "price_rejections": 0,
        "no_entry_bar": 0,
        "untradable": 0,
    }
    completed = 0

    batches = [
        clean_symbols[offset : offset + batch_size]
        for offset in range(0, len(clean_symbols), batch_size)
    ]
    for batch_number, batch_symbols in enumerate(batches, start=1):
        if progress_callback:
            progress_callback(
                completed,
                len(clean_symbols),
                f"Downloading {timeframe} batch {batch_number}/{len(batches)}",
            )

        try:
            frames, batch_errors = fetch_intraday_ohlcv_batch(
                batch_symbols,
                interval=timeframe,
                start=start_fetch,
                end=end_fetch,
                batch_size=batch_size,
                download_threads=download_threads,
                retries=2,
                cache_ttl_seconds=6 * 60 * 60,
            )
        except Exception as exc:
            frames = {}
            batch_errors = {symbol: str(exc) for symbol in batch_symbols}

        for symbol in batch_symbols:
            if symbol in batch_errors:
                totals["data_error"] += 1
                if len(errors) < 12:
                    errors.append(f"{symbol}: {batch_errors[symbol]}")
            else:
                candles = frames.get(symbol, pd.DataFrame())
                if candles is None or candles.empty:
                    totals["no_data"] += 1
                else:
                    try:
                        symbol_trades, symbol_stats = simulate_symbol_trades(
                            candles,
                            symbol,
                            timeframe=timeframe,
                            start_date=start_date,
                            end_date=end_date,
                            minimum_session_volume=minimum_session_volume,
                            min_price=min_price,
                            max_price=max_price,
                            capital_per_trade=capital_per_trade,
                            charges_bps_round_trip=charges_bps_round_trip,
                            slippage_bps_per_side=slippage_bps_per_side,
                            selected_strategy=selected_strategy,
                        )
                        matches.extend(symbol_trades)
                        for key in symbol_stats:
                            totals[key] = totals.get(key, 0) + int(symbol_stats[key])
                    except Exception as exc:
                        totals["data_error"] += 1
                        if len(errors) < 12:
                            errors.append(f"{symbol}: {exc}")

            completed += 1
            if progress_callback:
                progress_callback(completed, len(clean_symbols), symbol)

    matches.sort(key=lambda row: (str(row["Exit Time"]), str(row["Symbol"])))
    stats: dict[str, object] = {
        "symbols_total": len(clean_symbols),
        "symbols_processed": completed,
        "trades": len(matches),
        "counts": totals,
        "errors": errors,
        "timeframe": timeframe,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "minimum_session_volume": minimum_session_volume,
        "selected_strategy": selected_strategy,
        "capital_per_trade": capital_per_trade,
        "charges_bps_round_trip": charges_bps_round_trip,
        "slippage_bps_per_side": slippage_bps_per_side,
        "data_source": "Yahoo Finance intraday OHLCV",
    }
    return matches, stats
