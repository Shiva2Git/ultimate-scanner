from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

from markets.nse.data_provider import fetch_daily_ohlcv_batch
from markets.nse.intraday_data_provider import fetch_intraday_ohlcv_batch
from markets.nse.intraday_indicators import add_intraday_indicators
from markets.nse.intraday_strategies import (
    detect_impulse_consolidation_pattern,
    evaluate_intraday_strategies,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
INDIA_TZ = ZoneInfo("Asia/Kolkata")
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60}
ALL_TIMEFRAMES = ["1D", "1h", "15m", "5m"]


def load_intraday_universe(
    csv_path: object = "equity_l.csv",
    *,
    eq_series_only: bool = True,
) -> tuple[list[str], str | None]:
    if hasattr(csv_path, "read"):
        csv_path.seek(0)
        source_name = getattr(csv_path, "name", "uploaded CSV")
        frame = pd.read_csv(csv_path)
    else:
        path = Path(str(csv_path))
        if not path.is_absolute():
            path = ROOT_DIR / path
        if not path.exists():
            raise FileNotFoundError(
                f"Stock universe file not found: {path.name}. Upload an NSE equity CSV or add it to the repository root."
            )
        source_name = path.name
        frame = pd.read_csv(path)

    if frame.empty:
        raise ValueError(f"The stock universe file {source_name} is empty.")

    frame.columns = [str(column).strip().upper() for column in frame.columns]
    symbol_column = next(
        (
            column
            for column in ["SYMBOL", "TRADINGSYMBOL", "TRADING SYMBOL", "TICKER", "NAME OF COMPANY"]
            if column in frame.columns
        ),
        None,
    )
    if symbol_column is None:
        if len(frame.columns) == 1:
            symbol_column = frame.columns[0]
        else:
            raise ValueError(
                f"Could not identify a symbol column in {source_name}. Expected SYMBOL or TRADINGSYMBOL."
            )

    series_column = next(
        (column for column in ["SERIES", "SERIES CODE"] if column in frame.columns),
        None,
    )
    warning = None
    if eq_series_only and series_column:
        frame[series_column] = frame[series_column].astype(str).str.strip().str.upper()
        frame = frame[frame[series_column] == "EQ"]
    elif eq_series_only and not series_column:
        warning = "No SERIES column was found; using all symbols in the supplied CSV."

    symbols: list[str] = []
    for raw in frame[symbol_column].dropna().astype(str):
        symbol = raw.strip().upper()
        if not symbol or symbol in {"SYMBOL", "NAN", "NONE"}:
            continue
        if symbol.endswith(".NS"):
            symbol = symbol[:-3]
        if symbol.endswith("-EQ"):
            symbol = symbol[:-3]
        if symbol.endswith(("-BE", "-BZ")):
            continue
        if symbol not in symbols:
            symbols.append(symbol)

    if not symbols:
        raise ValueError("No NSE symbols remained after applying the universe filters.")
    return symbols, warning


def _local_now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(INDIA_TZ)
    if value.tzinfo is None:
        return value.replace(tzinfo=INDIA_TZ)
    return value.astimezone(INDIA_TZ)


def _prepare_symbol_history(
    candles: pd.DataFrame,
    *,
    selected_date: date,
    timeframe: str,
    now: datetime | None = None,
) -> tuple[pd.DataFrame, str | None]:
    if candles is None or candles.empty:
        return pd.DataFrame(), "no_data"

    frame = candles.sort_index()
    frame = frame[frame.index.date <= selected_date]
    if frame.empty:
        return pd.DataFrame(), "no_selected_session"

    local_now = _local_now(now)
    if timeframe == "1D":
        # Daily data contains one candle per session. During market hours, do
        # not use today's still-forming daily candle; use the previous close.
        if selected_date == local_now.date() and local_now.time() < datetime.strptime("15:30", "%H:%M").time():
            frame = frame[frame.index.date < selected_date]
        if frame.empty:
            return pd.DataFrame(), "no_selected_session"

        try:
            prepared = add_intraday_indicators(frame)
        except Exception as exc:
            return pd.DataFrame(), f"indicator_error: {exc}"

        latest = prepared.iloc[-1]
        required = ["EMA9", "EMA20", "ATR14", "AVG_VOLUME20", "REL_VOLUME", "BODY_PCT"]
        if any(pd.isna(latest.get(column)) for column in required):
            return pd.DataFrame(), "indicators_not_ready"
        return prepared, None

    available_session = frame[frame.index.date == selected_date]
    if available_session.empty:
        return pd.DataFrame(), "no_selected_session"

    minutes = TIMEFRAME_MINUTES[timeframe]
    bar_end = frame.index + pd.Timedelta(minutes=minutes)
    market_close = frame.index.normalize() + pd.Timedelta(hours=15, minutes=30)
    if timeframe == "1h":
        bar_end = bar_end.where(bar_end <= market_close, market_close)
    completed_mask = bar_end <= market_close
    if selected_date == local_now.date():
        completed_mask = completed_mask & (bar_end <= local_now)
    frame = frame[completed_mask]

    session = frame[frame.index.date == selected_date]
    if session.empty:
        return pd.DataFrame(), "no_completed_bars"

    try:
        prepared = add_intraday_indicators(frame)
    except Exception as exc:
        return pd.DataFrame(), f"indicator_error: {exc}"

    selected_bars = prepared[prepared.index.date == selected_date]
    if selected_bars.empty:
        return pd.DataFrame(), "no_completed_bars"

    latest = selected_bars.iloc[-1]
    required = ["EMA9", "EMA20", "VWAP", "ATR14", "AVG_VOLUME20", "REL_VOLUME", "BODY_PCT"]
    if any(pd.isna(latest.get(column)) for column in required):
        return pd.DataFrame(), "indicators_not_ready"

    return prepared, None


def scan_intraday_universe(
    symbols: list[str],
    selected_date: date,
    *,
    timeframe: str,
    enabled_strategies: list[str],
    min_price: float = 0.0,
    max_price: float = float("inf"),
    min_daily_volume: int = 20000,
    batch_size: int = 50,
    download_threads: int = 4,
    progress_callback: Callable[[int, int, str], None] | None = None,
    now: datetime | None = None,
    pattern_watchlist: bool = False,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    if timeframe not in {*TIMEFRAME_MINUTES, "1D"}:
        raise ValueError("Timeframe must be 1D, 1h, 15m or 5m.")
    if batch_size < 1:
        raise ValueError("Batch size must be at least 1.")
    if min_daily_volume < 0:
        raise ValueError("Minimum daily volume cannot be negative.")

    min_daily_volume = int(min_daily_volume)
    matches: list[dict[str, object]] = []
    counts = {
        "no_data": 0,
        "no_selected_session": 0,
        "no_completed_bars": 0,
        "indicators_not_ready": 0,
        "volume_filter": 0,
        "price_filter": 0,
        "no_signal": 0,
        "data_error": 0,
    }
    errors: list[str] = []
    total = len(symbols)
    completed = 0

    lookback_days = {
        "1D": 90,
        "1h": 30,
        "15m": 10,
        "5m": 10,
    }[timeframe]
    start_date = selected_date - timedelta(days=lookback_days)
    end_date = selected_date + timedelta(days=1)
    local_now = _local_now(now)
    cache_ttl = 60 if selected_date == local_now.date() else 6 * 60 * 60
    batch_count = (total + batch_size - 1) // batch_size

    for batch_number, offset in enumerate(range(0, total, batch_size), start=1):
        batch_symbols = symbols[offset : offset + batch_size]
        if progress_callback:
            progress_callback(
                completed,
                total,
                f"Downloading {timeframe} batch {batch_number}/{batch_count}",
            )

        try:
            if timeframe == "1D":
                frames, batch_errors = fetch_daily_ohlcv_batch(
                    batch_symbols,
                    start=start_date,
                    end=end_date,
                    batch_size=batch_size,
                    download_threads=download_threads,
                    retries=2,
                )
            else:
                frames, batch_errors = fetch_intraday_ohlcv_batch(
                    batch_symbols,
                    interval=timeframe,
                    start=start_date,
                    end=end_date,
                    batch_size=batch_size,
                    download_threads=download_threads,
                    retries=2,
                    cache_ttl_seconds=cache_ttl,
                )
        except Exception as exc:
            frames = {}
            batch_errors = {symbol: str(exc) for symbol in batch_symbols}

        for symbol in batch_symbols:
            if symbol in batch_errors:
                counts["data_error"] += 1
                if len(errors) < 8:
                    errors.append(f"{symbol}: {batch_errors[symbol]}")
            else:
                candles = frames.get(symbol, pd.DataFrame())
                prepared, failure = _prepare_symbol_history(
                    candles,
                    selected_date=selected_date,
                    timeframe=timeframe,
                    now=local_now,
                )
                if failure:
                    reason = failure.split(":", 1)[0]
                    counts[reason] = counts.get(reason, 0) + 1
                    if reason == "indicator_error" and len(errors) < 8:
                        errors.append(f"{symbol}: {failure}")
                else:
                    latest = prepared.iloc[-1]
                    last_close = float(latest["Close"])
                    session_volume = int(float(latest["SESSION_VOLUME"]))
                    if session_volume < min_daily_volume:
                        counts["volume_filter"] += 1
                    elif not min_price <= last_close <= max_price:
                        counts["price_filter"] += 1
                    else:
                        if pattern_watchlist:
                            pattern = detect_impulse_consolidation_pattern(
                                prepared,
                                timeframe=timeframe,
                            )
                            signals = [pattern] if pattern is not None else []
                        else:
                            signals = evaluate_intraday_strategies(
                                prepared,
                                timeframe=timeframe,
                                enabled_strategies=enabled_strategies,
                            )
                        if not signals:
                            counts["no_signal"] += 1
                        for signal in signals:
                            row = {
                                "Symbol": symbol,
                                "Date": pd.Timestamp(signal.get("Candle Time", selected_date)).date().isoformat(),
                                "Session Volume": session_volume,
                                **signal,
                            }
                            matches.append(row)

            completed += 1
            if progress_callback:
                progress_callback(completed, total, symbol)

    matches.sort(
        key=lambda row: (
            str(row["Timeframe"]),
            str(row["Strategy"]),
            str(row["Side"]),
            str(row["Symbol"]),
        )
    )
    stats = {
        "symbols_total": total,
        "symbols_scanned": total - counts["data_error"] - counts["no_data"],
        "matches_found": len(matches),
        "counts": counts,
        "errors": errors,
        "timeframe": timeframe,
        "minimum_daily_volume": min_daily_volume,
        "pattern_watchlist": bool(pattern_watchlist),
        "download_mode": "Yahoo Finance daily/intraday batch",
        "batch_size": batch_size,
        "download_threads": download_threads,
    }
    return matches, stats
