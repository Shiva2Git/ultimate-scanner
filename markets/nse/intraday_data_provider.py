from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime
from threading import RLock
from time import monotonic, sleep
from typing import Iterable

import pandas as pd
import yfinance as yf

OHLCV_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]
MARKET_TIMEZONE = "Asia/Kolkata"

_CACHE_MAX_ENTRIES = 12000
_INTRADAY_CACHE: OrderedDict[
    tuple[str, str, str, str], tuple[float, pd.DataFrame]
] = OrderedDict()
_CACHE_LOCK = RLock()


def _empty_frame() -> pd.DataFrame:
    index = pd.DatetimeIndex([], tz=MARKET_TIMEZONE, name="Datetime")
    return pd.DataFrame(columns=OHLCV_COLUMNS, index=index)


def _to_yahoo_symbol(symbol: str) -> str:
    cleaned = str(symbol).strip().upper()
    if not cleaned:
        raise ValueError("Symbol cannot be empty.")
    if cleaned.endswith(".NS"):
        return cleaned
    if "." in cleaned:
        raise ValueError(f"Unsupported NSE symbol format: {cleaned}")
    return f"{cleaned}.NS"


def _cache_key(ticker: str, interval: str, start: object, end: object):
    return ticker, interval, str(start), str(end)


def _cache_get(key: tuple[str, str, str, str]) -> pd.DataFrame | None:
    now = monotonic()
    with _CACHE_LOCK:
        value = _INTRADAY_CACHE.get(key)
        if value is None:
            return None
        expires_at, frame = value
        if expires_at <= now:
            _INTRADAY_CACHE.pop(key, None)
            return None
        _INTRADAY_CACHE.move_to_end(key)
        return frame.copy()


def _cache_put(
    key: tuple[str, str, str, str],
    frame: pd.DataFrame,
    ttl_seconds: int,
) -> None:
    if ttl_seconds <= 0:
        return
    with _CACHE_LOCK:
        _INTRADAY_CACHE[key] = (monotonic() + ttl_seconds, frame.copy())
        _INTRADAY_CACHE.move_to_end(key)
        while len(_INTRADAY_CACHE) > _CACHE_MAX_ENTRIES:
            _INTRADAY_CACHE.popitem(last=False)


def _normalise_intraday_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return _empty_frame()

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
        raise ValueError(
            f"Yahoo intraday response is missing columns: {', '.join(missing)}"
        )

    result = pd.DataFrame(selected, index=frame.index)
    index = pd.DatetimeIndex(pd.to_datetime(result.index))
    if index.tz is None:
        index = index.tz_localize(MARKET_TIMEZONE)
    else:
        index = index.tz_convert(MARKET_TIMEZONE)

    result.index = index
    result.index.name = "Datetime"
    for column in OHLCV_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    result["Volume"] = result["Volume"].fillna(0)
    result = result.dropna(subset=["Open", "High", "Low", "Close"])
    result = result[(result["High"] >= result["Low"]) & (result["Open"] > 0)]
    result = result[~result.index.duplicated(keep="last")].sort_index()

    local_times = result.index.time
    result = result[
        (local_times >= datetime.strptime("09:15", "%H:%M").time())
        & (local_times < datetime.strptime("15:30", "%H:%M").time())
    ]
    return result[OHLCV_COLUMNS]


def _extract_ticker_frame(raw: pd.DataFrame, ticker: str, batch_size: int) -> pd.DataFrame:
    if raw is None or raw.empty:
        return _empty_frame()

    if not isinstance(raw.columns, pd.MultiIndex):
        if batch_size != 1:
            raise ValueError(
                "Yahoo returned flat columns for a multi-symbol request; refusing to assign mixed data."
            )
        return _normalise_intraday_frame(raw)

    selected_columns: dict[str, pd.Series] = {}
    for column in raw.columns:
        parts = tuple(str(item).strip() for item in column)
        field = next((item for item in parts if item in OHLCV_COLUMNS), None)
        ticker_match = any(item.upper() == ticker.upper() for item in parts)
        if field and ticker_match and field not in selected_columns:
            selected_columns[field] = raw[column]

    if not selected_columns:
        return _empty_frame()

    return _normalise_intraday_frame(
        pd.DataFrame(selected_columns, index=raw.index)
    )


def fetch_intraday_ohlcv_batch(
    symbols: Iterable[str],
    *,
    interval: str,
    start: date | datetime | str,
    end: date | datetime | str,
    batch_size: int = 50,
    download_threads: int = 4,
    retries: int = 2,
    cache_ttl_seconds: int = 60,
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    if interval not in {"5m", "15m", "1h"}:
        raise ValueError("Intraday interval must be 5m, 15m or 1h.")
    if batch_size < 1 or download_threads < 1 or retries < 0:
        raise ValueError("Invalid batch size, thread count or retry count.")

    ordered_symbols = list(
        dict.fromkeys(str(symbol).strip().upper() for symbol in symbols)
    )
    results: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}
    pending: list[tuple[str, str]] = []

    for symbol in ordered_symbols:
        try:
            ticker = _to_yahoo_symbol(symbol)
        except Exception as exc:
            errors[symbol] = str(exc)
            continue

        cached = _cache_get(_cache_key(ticker, interval, start, end))
        if cached is None:
            pending.append((symbol, ticker))
        else:
            results[symbol] = cached

    for offset in range(0, len(pending), batch_size):
        batch = pending[offset : offset + batch_size]
        tickers = [ticker for _, ticker in batch]
        raw = None
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            try:
                raw = yf.download(
                    tickers=tickers,
                    start=start,
                    end=end,
                    interval=interval,
                    auto_adjust=False,
                    actions=False,
                    prepost=False,
                    progress=False,
                    threads=download_threads,
                    group_by="ticker",
                    timeout=30,
                    keepna=False,
                )
                if raw is None or raw.empty:
                    raise RuntimeError(
                        f"Yahoo returned an empty {interval} response for {len(batch)} symbols."
                    )
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                if attempt < retries:
                    sleep(0.75 * (attempt + 1))

        if last_error is not None or raw is None or raw.empty:
            message = f"Yahoo {interval} batch download failed: {last_error or 'empty response'}"
            for symbol, _ in batch:
                errors[symbol] = message
            continue

        for symbol, ticker in batch:
            try:
                frame = _extract_ticker_frame(raw, ticker, len(batch))
            except Exception as exc:
                errors[symbol] = f"{ticker}: {exc}"
                continue

            results[symbol] = frame
            _cache_put(
                _cache_key(ticker, interval, start, end),
                frame,
                cache_ttl_seconds,
            )

    return results, errors


def clear_intraday_cache() -> None:
    with _CACHE_LOCK:
        _INTRADAY_CACHE.clear()
