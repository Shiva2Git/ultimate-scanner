from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime
from threading import RLock
from time import monotonic, sleep
from typing import Optional

import pandas as pd
import yfinance as yf

OHLCV_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]

_CACHE_TTL_SECONDS = 6 * 60 * 60
_EMPTY_CACHE_TTL_SECONDS = 20 * 60
_CACHE_MAX_ENTRIES = 12000
_CANDLE_CACHE: OrderedDict[tuple[str, str, str], tuple[float, pd.DataFrame]] = OrderedDict()
_CACHE_LOCK = RLock()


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


def _cache_key(ticker: str, start: object, end: object) -> tuple[str, str, str]:
    return ticker, str(start), str(end)


def _cache_get(key: tuple[str, str, str]) -> pd.DataFrame | None:
    now = monotonic()
    with _CACHE_LOCK:
        entry = _CANDLE_CACHE.get(key)
        if entry is None:
            return None
        expires_at, candles = entry
        if expires_at <= now:
            _CANDLE_CACHE.pop(key, None)
            return None
        _CANDLE_CACHE.move_to_end(key)
        return candles.copy()


def _cache_put(key: tuple[str, str, str], candles: pd.DataFrame) -> None:
    ttl = _CACHE_TTL_SECONDS if not candles.empty else _EMPTY_CACHE_TTL_SECONDS
    with _CACHE_LOCK:
        _CANDLE_CACHE[key] = (monotonic() + ttl, candles.copy())
        _CANDLE_CACHE.move_to_end(key)
        while len(_CANDLE_CACHE) > _CACHE_MAX_ENTRIES:
            _CANDLE_CACHE.popitem(last=False)


def _build_normalized_frame(
    selected: dict[str, pd.Series],
    index: pd.Index,
) -> pd.DataFrame:
    missing = [column for column in OHLCV_COLUMNS if column not in selected]
    if missing:
        raise ValueError(
            f"Yahoo Finance response is missing required columns: {', '.join(missing)}"
        )

    result = pd.DataFrame(selected, index=index)
    normalized_index = pd.DatetimeIndex(pd.to_datetime(result.index))
    if normalized_index.tz is not None:
        normalized_index = normalized_index.tz_localize(None)
    result.index = normalized_index.normalize()
    result.index.name = "Date"

    for column in OHLCV_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    result["Volume"] = result["Volume"].fillna(0)
    result = result.dropna(subset=["Open", "High", "Low", "Close"])
    result = result[~result.index.duplicated(keep="last")].sort_index()
    return result[OHLCV_COLUMNS]


def _normalise_yahoo_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize a single-ticker yfinance response."""
    if frame is None or frame.empty:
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

    return _build_normalized_frame(selected, frame.index)


def _normalise_yahoo_ticker_columns(
    frame: pd.DataFrame,
    ticker: str,
) -> pd.DataFrame:
    """Extract one ticker from either yfinance MultiIndex column orientation."""
    if frame is None or frame.empty:
        return _empty_ohlcv_frame()

    if not isinstance(frame.columns, pd.MultiIndex):
        return _normalise_yahoo_columns(frame)

    aliases = {ticker.strip().upper()}
    if ticker.strip().upper().endswith(".NS"):
        aliases.add(ticker.strip().upper()[:-3])

    selected: dict[str, pd.Series] = {}
    for column in frame.columns:
        parts = tuple(str(item).strip() for item in column)
        field = next((item for item in parts if item in OHLCV_COLUMNS), None)
        ticker_match = any(item.upper() in aliases for item in parts)
        if field and ticker_match and field not in selected:
            selected[field] = frame[column]

    if not selected:
        return _empty_ohlcv_frame()

    return _build_normalized_frame(selected, frame.index)


def fetch_daily_ohlcv_batch(
    symbols: list[str] | tuple[str, ...],
    *,
    start: date | datetime | str,
    end: date | datetime | str,
    batch_size: int = 50,
    download_threads: int = 8,
    retries: int = 2,
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """
    Download daily OHLCV for many NSE symbols in grouped Yahoo Finance requests.

    Successful candles are cached in-process for six hours. Confirmed empty
    ticker results are cached for twenty minutes. Failed requests are not cached.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1.")
    if download_threads < 1:
        raise ValueError("download_threads must be at least 1.")
    if retries < 0:
        raise ValueError("retries cannot be negative.")

    ordered_symbols = list(dict.fromkeys(str(symbol).strip().upper() for symbol in symbols))
    results: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}
    pending: list[tuple[str, str]] = []

    for symbol in ordered_symbols:
        try:
            ticker = to_yahoo_symbol(symbol)
        except Exception as exc:
            errors[symbol] = str(exc)
            continue

        cached = _cache_get(_cache_key(ticker, start, end))
        if cached is not None:
            results[symbol] = cached
        else:
            pending.append((symbol, ticker))

    for offset in range(0, len(pending), batch_size):
        batch = pending[offset : offset + batch_size]
        yahoo_tickers = [ticker for _, ticker in batch]
        raw: pd.DataFrame | None = None
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            try:
                raw = yf.download(
                    tickers=yahoo_tickers,
                    start=start,
                    end=end,
                    interval="1d",
                    auto_adjust=False,
                    actions=False,
                    progress=False,
                    threads=download_threads,
                    group_by="ticker",
                    timeout=25,
                )
                if raw is None or raw.empty:
                    raise RuntimeError(
                        f"Yahoo Finance returned an empty response for a batch of {len(batch)} symbols."
                    )
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                if attempt < retries:
                    sleep(0.5 * (attempt + 1))

        if last_error is not None or raw is None or raw.empty:
            message = f"Yahoo Finance batch download failed: {last_error or 'empty response'}"
            for symbol, _ in batch:
                errors[symbol] = message
            continue

        if not isinstance(raw.columns, pd.MultiIndex) and len(batch) > 1:
            message = (
                "Yahoo Finance returned single-ticker columns for a multi-symbol request; "
                "the batch was not assigned to avoid mixing stock data."
            )
            for symbol, _ in batch:
                errors[symbol] = message
            continue

        for symbol, ticker in batch:
            try:
                candles = _normalise_yahoo_ticker_columns(raw, ticker)
            except Exception as exc:
                errors[symbol] = f"Could not normalize Yahoo Finance data for {ticker}: {exc}"
                continue

            results[symbol] = candles
            _cache_put(_cache_key(ticker, start, end), candles)

    return results, errors


def fetch_daily_ohlcv(
    symbol: str,
    *,
    period: str = "2y",
    start: Optional[date | datetime | str] = None,
    end: Optional[date | datetime | str] = None,
) -> pd.DataFrame:
    """
    Download daily OHLCV candles for one NSE symbol from Yahoo Finance.

    The returned index is a timezone-naive daily session date.
    """
    ticker = to_yahoo_symbol(symbol)

    if start is None and end is None:
        request: dict[str, object] = {
            "tickers": ticker,
            "period": period,
            "interval": "1d",
            "auto_adjust": False,
            "actions": False,
            "progress": False,
            "threads": False,
            "timeout": 25,
        }
        raw = yf.download(**request)
        if raw is None or raw.empty:
            return _empty_ohlcv_frame()
        candles = _normalise_yahoo_columns(raw)
        if candles.empty:
            return _empty_ohlcv_frame()
        return candles

    if start is None or end is None:
        raise ValueError("Provide both start and end dates for a date-range download.")

    frames, errors = fetch_daily_ohlcv_batch(
        [symbol],
        start=start,
        end=end,
        batch_size=1,
        download_threads=1,
        retries=2,
    )
    if symbol.strip().upper() in errors:
        raise RuntimeError(errors[symbol.strip().upper()])
    return frames.get(symbol.strip().upper(), _empty_ohlcv_frame())
