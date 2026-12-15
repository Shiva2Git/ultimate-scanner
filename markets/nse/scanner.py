from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from markets.nse.data_provider import fetch_daily_ohlcv_batch
from markets.nse.pattern_detector import analyze_three_candle_impulse_consolidation


ROOT_DIR = Path(__file__).resolve().parents[2]
BatchFetcher = Callable[..., tuple[dict[str, pd.DataFrame], dict[str, str]]]


def load_nse_symbols(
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
                f"Stock universe file not found: {path.name}. Upload the NSE equity CSV here or add it to the repository root."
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
        warning = "No SERIES column was found; using all symbols in the supplied CSV as the universe."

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
        if symbol and symbol not in symbols:
            symbols.append(symbol)

    if not symbols:
        raise ValueError("No NSE symbols were found after applying the selected series filter.")

    return symbols, warning


def _scan_symbol_candles(
    symbol: str,
    candles: pd.DataFrame,
    selected_date: date,
    *,
    min_price: float,
    max_price: float,
    min_daily_volume: int,
) -> tuple[dict[str, object] | None, str | None, list[str]]:
    if candles is None or candles.empty:
        return None, "no_data", []

    candles = candles.sort_index()
    candles = candles[candles.index.date <= selected_date]
    if candles.empty or candles.index[-1].date() != selected_date:
        return None, "no_selected_day_candle", []

    if len(candles) < 3:
        return None, "insufficient_daily_candles", []

    last_three = candles.tail(3)
    day_3 = last_three.iloc[-1]
    close_price = float(day_3["Close"])
    volume_value = float(day_3["Volume"]) if pd.notna(day_3["Volume"]) else 0.0
    volume = max(0, int(volume_value))

    if not min_price <= close_price <= max_price:
        return None, "price_filter", []
    if volume < min_daily_volume:
        return None, "volume_filter", []

    pattern, pattern_failures = analyze_three_candle_impulse_consolidation(last_three)
    if pattern is None:
        return None, "pattern_not_found", pattern_failures

    row = {
        "Symbol": symbol,
        "Pattern": pattern["pattern_name"],
        "Candle 1 Date": pattern["candle_1_date"],
        "Candle 1 Gain %": pattern["candle_1_gain_pct"],
        "Candle 1 Body %": pattern["candle_1_body_pct"],
        "Candle 2 Date": pattern["candle_2_date"],
        "Candle 2 Body %": pattern["candle_2_body_pct"],
        "Candle 3 Date": pattern["candle_3_date"],
        "Candle 3 Body %": pattern["candle_3_body_pct"],
        "Close": round(close_price, 2),
        "Volume": volume,
        "Candle 1 High": pattern["candle_1_high"],
        "Candle 1 Low": pattern["candle_1_low"],
        "_pattern": pattern,
    }
    return row, None, []


def scan_nse_universe(
    symbols: list[str],
    selected_date: date,
    *,
    min_price: float,
    max_price: float,
    min_daily_volume: int,
    batch_size: int = 50,
    download_threads: int = 8,
    progress_callback: Callable[[int, int, str], None] | None = None,
    batch_fetcher: BatchFetcher | None = None,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    matches: list[dict[str, object]] = []
    counts = {
        "no_data": 0,
        "no_selected_day_candle": 0,
        "insufficient_daily_candles": 0,
        "price_filter": 0,
        "volume_filter": 0,
        "pattern_not_found": 0,
        "data_error": 0,
    }
    pattern_failures: dict[str, int] = {}
    errors: list[str] = []
    total = len(symbols)
    completed = 0

    if batch_size < 1:
        raise ValueError("batch_size must be at least 1.")
    downloader = batch_fetcher or fetch_daily_ohlcv_batch

    start_date = selected_date - timedelta(days=45)
    end_date = selected_date + timedelta(days=1)
    batch_count = (total + batch_size - 1) // batch_size

    for batch_number, offset in enumerate(range(0, total, batch_size), start=1):
        batch_symbols = symbols[offset : offset + batch_size]
        if progress_callback:
            progress_callback(
                completed,
                total,
                f"Downloading batch {batch_number}/{batch_count}",
            )

        try:
            batch_frames, batch_errors = downloader(
                tuple(batch_symbols),
                start=start_date,
                end=end_date,
                download_threads=download_threads,
            )
        except Exception as exc:
            batch_frames = {}
            batch_errors = {symbol: str(exc) for symbol in batch_symbols}

        for symbol in batch_symbols:
            if symbol in batch_errors:
                counts["data_error"] += 1
                if len(errors) < 8:
                    errors.append(f"{symbol}: {batch_errors[symbol]}")
            else:
                candles = batch_frames.get(symbol, pd.DataFrame())
                try:
                    row, reason, symbol_pattern_failures = _scan_symbol_candles(
                        symbol,
                        candles,
                        selected_date,
                        min_price=min_price,
                        max_price=max_price,
                        min_daily_volume=min_daily_volume,
                    )
                    if row is not None:
                        matches.append(row)
                    elif reason:
                        counts[reason] += 1
                    for failure in symbol_pattern_failures:
                        pattern_failures[failure] = pattern_failures.get(failure, 0) + 1
                except Exception as exc:
                    counts["data_error"] += 1
                    if len(errors) < 8:
                        errors.append(f"{symbol}: {exc}")

            completed += 1
            if progress_callback:
                progress_callback(completed, total, symbol)

    matches.sort(
        key=lambda row: (
            -float(row["Candle 1 Gain %"]),
            -float(row["Candle 1 Body %"]),
            row["Symbol"],
        )
    )
    stats = {
        "symbols_total": total,
        "symbols_scanned": total - counts["data_error"] - counts["no_data"],
        "matches_found": len(matches),
        "counts": counts,
        "pattern_failures": pattern_failures,
        "errors": errors,
        "download_mode": "Yahoo Finance batch download",
        "batch_size": batch_size,
        "download_threads": download_threads,
    }
    return matches, stats
