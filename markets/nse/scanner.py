from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from markets.nse.data_provider import fetch_daily_ohlcv
from markets.nse.pattern_detector import detect_daily_swing_pattern


ROOT_DIR = Path(__file__).resolve().parents[2]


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


def _scan_one_symbol(
    symbol: str,
    selected_date: date,
    *,
    min_price: float,
    max_price: float,
    min_daily_volume: int,
    history_days: int,
) -> tuple[dict[str, object] | None, str | None]:
    start_date = selected_date - timedelta(days=history_days)
    end_date = selected_date + timedelta(days=1)

    candles = fetch_daily_ohlcv(
        symbol,
        start=start_date,
        end=end_date,
    )
    if candles.empty:
        return None, "no_data"

    candles = candles.sort_index()
    candles = candles[candles.index.date <= selected_date]
    if candles.empty or candles.index[-1].date() != selected_date:
        return None, "no_selected_day_candle"

    day = candles.iloc[-1]
    close_price = float(day["Close"])
    volume = int(float(day["Volume"]))

    if not min_price <= close_price <= max_price:
        return None, "price_filter"
    if volume < min_daily_volume:
        return None, "volume_filter"

    pattern = detect_daily_swing_pattern(candles)
    if pattern is None:
        return None, "pattern_not_found"

    row = {
        "Symbol": symbol,
        "Date": selected_date.isoformat(),
        "Stage": pattern["pattern_stage"],
        "Close": round(close_price, 2),
        "Volume": volume,
        "Impulse %": pattern["impulse_gain_pct"],
        "Higher Low %": pattern["higher_low_pct"],
        "Higher High %": pattern["higher_high_pct"],
        "Retracement %": pattern["retracement_pct"],
        "Swing Low 1": pattern["swing_low_1"],
        "Impulse High": pattern["impulse_high"],
        "Higher Low": pattern["higher_low"],
        "Higher High": pattern["higher_high"],
        "Breakout Level": pattern["breakout_level"],
        "_pattern": pattern,
    }
    return row, None


def scan_nse_universe(
    symbols: list[str],
    selected_date: date,
    *,
    min_price: float,
    max_price: float,
    min_daily_volume: int,
    history_days: int = 730,
    max_workers: int = 5,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    matches: list[dict[str, object]] = []
    counts = {
        "no_data": 0,
        "no_selected_day_candle": 0,
        "price_filter": 0,
        "volume_filter": 0,
        "pattern_not_found": 0,
        "data_error": 0,
    }
    errors: list[str] = []
    total = len(symbols)
    completed = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                _scan_one_symbol,
                symbol,
                selected_date,
                min_price=min_price,
                max_price=max_price,
                min_daily_volume=min_daily_volume,
                history_days=history_days,
            ): symbol
            for symbol in symbols
        }

        for future in as_completed(futures):
            symbol = futures[future]
            try:
                row, reason = future.result()
                if row is not None:
                    matches.append(row)
                elif reason:
                    counts[reason] += 1
            except Exception as exc:
                counts["data_error"] += 1
                if len(errors) < 8:
                    errors.append(f"{symbol}: {exc}")

            completed += 1
            if progress_callback:
                progress_callback(completed, total, symbol)

    matches.sort(
        key=lambda row: (
            row["Stage"] != "Breakout Confirmed",
            row["Stage"] != "Higher High + Higher Low",
            row["Symbol"],
        )
    )
    stats = {
        "symbols_total": total,
        "symbols_scanned": total - counts["data_error"] - counts["no_data"],
        "matches_found": len(matches),
        "counts": counts,
        "errors": errors,
    }
    return matches, stats
