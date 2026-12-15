from __future__ import annotations

from datetime import date, datetime
from typing import Optional

import pandas as pd
import yfinance as yf

OHLCV_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def to_yahoo_symbol(symbol: str) -> str:
    """Convert an NSE cash-market symbol to Yahoo Finance notation."""
    cleaned = str(symbol).strip().upper()
    if not cleaned:
        raise ValueError("Symbol cannot be empty.")
    if cleaned.endswith(".NS") or cleaned.startswith("^"):
        return cleaned
    if "." in cleaned:
        raise ValueError(
            f"Unexpected NSE symbol format '{cleaned}'. Pass the NSE symbol without an exchange suffix."
        )
    return f"{cleaned}.NS"


def _empty_ohlcv_frame() -> pd.DataFrame:
    return pd.DataFrame(
        columns=OHLCV_COLUMNS,
        index=pd.DatetimeIndex([], name="Date"),
    )


def _normalise_yahoo_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Flatten yfinance's single-ticker or MultiIndex column layouts."""
    if frame.empty:
        return _empty_ohlcv_frame()

    selected: dict[str, pd.Series] = {}
    for column in frame.columns:
        candidates = column if isinstance(column, tuple) else (column,)
        field = next(
            (str(item) for item in candidates if str(item) in OHLCV_COLUMNS),
            None,
        )
        if field and field not in selected:
            selected[field] = frame[column]

    missing = [column for column in OHLCV_COLUMNS if column not in selected]
    if missing:
        raise ValueError(f"Yahoo Finance response is missing required columns: {', '.join(missing)}")

    result = pd.DataFrame(selected, index=frame.index)
    index = pd.to_datetime(result.index)
    if getattr(index, "tz", None) is not None:
        index = index.tz_localize(None)
    result.index = index.normalize()
    result.index.name = "Date"

    for column in OHLCV_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    result = result.dropna(subset=["Open", "High", "Low", "Close"])
    result = result[~result.index.duplicated(keep="last")].sort_index()
    return result


def fetch_daily_ohlcv(
    symbol: str,
    *,
    period: str = "2y",
    start: Optional[date | datetime | str] = None,
    end: Optional[date | datetime | str] = None,
) -> pd.DataFrame:
    """
    Download daily OHLCV candles for one NSE symbol from Yahoo Finance.

    Provide either a Yahoo Finance period (for example '1y') or a start/end
    date range. The returned index is a timezone-naive daily session date.
    An empty frame means Yahoo returned no candles for this symbol/range.
    """
    ticker = to_yahoo_symbol(symbol)

    request: dict[str, object] = {
        "tickers": ticker,
        "interval": "1d",
        "auto_adjust": False,
        "actions": False,
        "progress": False,
        "threads": False,
        "group_by": "column",
        "timeout": 20,
    }

    if start is not None or end is not None:
        request["start"] = start
        request["end"] = end
    else:
        request["period"] = period

    raw = yf.download(**request)
    if raw is None or raw.empty:
        return _empty_ohlcv_frame()

    candles = _normalise_yahoo_columns(raw)
    if candles.empty:
        raise ValueError(f"No valid OHLCV rows were returned for {ticker}.")

    return candles
