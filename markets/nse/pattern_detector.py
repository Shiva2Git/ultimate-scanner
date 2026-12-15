from __future__ import annotations

import pandas as pd


REQUIRED_OHLCV = {"Open", "High", "Low", "Close", "Volume"}


def _candle_shape(row: pd.Series) -> dict[str, float | bool]:
    open_price = float(row["Open"])
    high_price = float(row["High"])
    low_price = float(row["Low"])
    close_price = float(row["Close"])

    candle_range = high_price - low_price
    if open_price <= 0 or candle_range <= 0:
        return {
            "bullish": False,
            "bearish": False,
            "gain_pct": 0.0,
            "body_pct": 100.0,
            "upper_wick_pct": 100.0,
            "lower_wick_pct": 100.0,
        }

    body = abs(close_price - open_price)
    upper_wick = high_price - max(open_price, close_price)
    lower_wick = min(open_price, close_price) - low_price

    return {
        "bullish": close_price > open_price,
        "bearish": close_price < open_price,
        "gain_pct": (close_price - open_price) / open_price * 100,
        "body_pct": body / candle_range * 100,
        "upper_wick_pct": upper_wick / candle_range * 100,
        "lower_wick_pct": lower_wick / candle_range * 100,
    }


def detect_three_candle_impulse_consolidation(
    candles: pd.DataFrame,
    *,
    min_impulse_gain_pct: float = 3.0,
    max_impulse_gain_pct: float = 5.0,
    min_impulse_body_pct: float = 60.0,
    max_impulse_upper_wick_pct: float = 20.0,
    max_impulse_lower_wick_pct: float = 20.0,
    max_consolidation_body_pct: float = 40.0,
    max_consolidation_upper_wick_pct: float = 30.0,
    max_consolidation_lower_wick_pct: float = 30.0,
) -> dict[str, object] | None:
    """
    Detect the requested three-session NSE daily candle pattern.

    Candle 1:
      - Bullish close
      - Open-to-close gain between 3% and 5%, inclusive
      - Real body at least 60% of the full candle range
      - Upper and lower wicks each no more than 20% of the full range

    Candles 2 and 3:
      - Both bearish closes
      - Each real body no more than 40% of its full candle range
      - Each upper and lower wick no more than 30% of its full range

    The input is sorted chronologically and only the last three rows are tested.
    The caller must cut the data off at the selected scan date.
    """
    if candles is None or candles.empty or not REQUIRED_OHLCV.issubset(candles.columns):
        return None

    frame = candles.copy().sort_index()
    frame = frame[~frame.index.duplicated(keep="last")].tail(3)
    if len(frame) != 3:
        return None

    shapes = [_candle_shape(frame.iloc[position]) for position in range(3)]
    impulse, consolidation_1, consolidation_2 = shapes

    impulse_gain = float(impulse["gain_pct"])
    candle_1_is_valid = (
        bool(impulse["bullish"])
        and min_impulse_gain_pct <= impulse_gain <= max_impulse_gain_pct
        and float(impulse["body_pct"]) >= min_impulse_body_pct
        and float(impulse["upper_wick_pct"]) <= max_impulse_upper_wick_pct
        and float(impulse["lower_wick_pct"]) <= max_impulse_lower_wick_pct
    )

    def is_small_bearish_consolidation(shape: dict[str, float | bool]) -> bool:
        return (
            bool(shape["bearish"])
            and float(shape["body_pct"]) <= max_consolidation_body_pct
            and float(shape["upper_wick_pct"]) <= max_consolidation_upper_wick_pct
            and float(shape["lower_wick_pct"]) <= max_consolidation_lower_wick_pct
        )

    if not candle_1_is_valid:
        return None
    if not is_small_bearish_consolidation(consolidation_1):
        return None
    if not is_small_bearish_consolidation(consolidation_2):
        return None

    dates = [pd.Timestamp(value).date().isoformat() for value in frame.index]
    rows = [frame.iloc[position] for position in range(3)]

    return {
        "pattern_name": "3-Day Bullish Impulse + 2-Day Bearish Consolidation",
        "pattern_stage": "Three-Candle Pattern Formed",
        "candle_1_date": dates[0],
        "candle_2_date": dates[1],
        "candle_3_date": dates[2],
        "candle_1_open": round(float(rows[0]["Open"]), 2),
        "candle_1_high": round(float(rows[0]["High"]), 2),
        "candle_1_low": round(float(rows[0]["Low"]), 2),
        "candle_1_close": round(float(rows[0]["Close"]), 2),
        "candle_2_open": round(float(rows[1]["Open"]), 2),
        "candle_2_high": round(float(rows[1]["High"]), 2),
        "candle_2_low": round(float(rows[1]["Low"]), 2),
        "candle_2_close": round(float(rows[1]["Close"]), 2),
        "candle_3_open": round(float(rows[2]["Open"]), 2),
        "candle_3_high": round(float(rows[2]["High"]), 2),
        "candle_3_low": round(float(rows[2]["Low"]), 2),
        "candle_3_close": round(float(rows[2]["Close"]), 2),
        "candle_1_gain_pct": round(impulse_gain, 2),
        "candle_1_body_pct": round(float(impulse["body_pct"]), 2),
        "candle_1_upper_wick_pct": round(float(impulse["upper_wick_pct"]), 2),
        "candle_1_lower_wick_pct": round(float(impulse["lower_wick_pct"]), 2),
        "candle_2_body_pct": round(float(consolidation_1["body_pct"]), 2),
        "candle_2_upper_wick_pct": round(float(consolidation_1["upper_wick_pct"]), 2),
        "candle_2_lower_wick_pct": round(float(consolidation_1["lower_wick_pct"]), 2),
        "candle_3_body_pct": round(float(consolidation_2["body_pct"]), 2),
        "candle_3_upper_wick_pct": round(float(consolidation_2["upper_wick_pct"]), 2),
        "candle_3_lower_wick_pct": round(float(consolidation_2["lower_wick_pct"]), 2),
        "candle_1_high": round(float(rows[0]["High"]), 2),
        "candle_1_low": round(float(rows[0]["Low"]), 2),
        "close_price": round(float(rows[2]["Close"]), 2),
    }
