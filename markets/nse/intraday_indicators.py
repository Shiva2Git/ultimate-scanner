from __future__ import annotations

import pandas as pd

REQUIRED_COLUMNS = {"Open", "High", "Low", "Close", "Volume"}


def add_intraday_indicators(candles: pd.DataFrame) -> pd.DataFrame:
    if candles is None or candles.empty:
        return pd.DataFrame()
    if not REQUIRED_COLUMNS.issubset(candles.columns):
        missing = sorted(REQUIRED_COLUMNS - set(candles.columns))
        raise ValueError(f"Intraday OHLCV data is missing: {', '.join(missing)}")

    frame = candles.copy().sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]

    for column in REQUIRED_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    frame["Volume"] = frame["Volume"].fillna(0).clip(lower=0)

    frame["EMA9"] = frame["Close"].ewm(
        span=9, adjust=False, min_periods=9
    ).mean()
    frame["EMA20"] = frame["Close"].ewm(
        span=20, adjust=False, min_periods=20
    ).mean()

    typical_price = (frame["High"] + frame["Low"] + frame["Close"]) / 3.0
    session = pd.Index(frame.index.date, name="Session")
    price_volume = typical_price * frame["Volume"]
    cumulative_pv = price_volume.groupby(session).cumsum()
    cumulative_volume = frame["Volume"].groupby(session).cumsum()
    frame["SESSION_VOLUME"] = cumulative_volume
    frame["VWAP"] = cumulative_pv.div(
        cumulative_volume.where(cumulative_volume > 0)
    )

    previous_close = frame["Close"].shift(1)
    true_range = pd.concat(
        [
            frame["High"] - frame["Low"],
            (frame["High"] - previous_close).abs(),
            (frame["Low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    frame["ATR14"] = true_range.ewm(
        alpha=1 / 14, adjust=False, min_periods=14
    ).mean()

    frame["AVG_VOLUME20"] = frame["Volume"].shift(1).rolling(
        window=20, min_periods=20
    ).mean()

    full_range = frame["High"] - frame["Low"]
    valid_range = full_range.where(full_range > 0)
    frame["BODY_PCT"] = (
        (frame["Close"] - frame["Open"]).abs().div(valid_range) * 100
    )
    frame["RANGE"] = frame["High"] - frame["Low"]
    frame["REL_VOLUME"] = frame["Volume"].div(
        frame["AVG_VOLUME20"].where(frame["AVG_VOLUME20"] > 0)
    )
    return frame
