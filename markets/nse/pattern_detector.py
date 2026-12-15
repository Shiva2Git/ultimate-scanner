from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Pivot:
    index: int
    kind: str
    price: float


def _confirmed_pivots(
    frame: pd.DataFrame,
    left_bars: int = 3,
    right_bars: int = 3,
    min_swing_pct: float = 1.0,
) -> list[Pivot]:
    highs = frame["High"].astype(float).to_numpy()
    lows = frame["Low"].astype(float).to_numpy()
    raw: list[Pivot] = []

    for index in range(left_bars, len(frame) - right_bars):
        high_window = highs[index - left_bars:index + right_bars + 1]
        low_window = lows[index - left_bars:index + right_bars + 1]

        is_high = highs[index] >= high_window.max() and highs[index] > highs[index + 1:index + right_bars + 1].max()
        is_low = lows[index] <= low_window.min() and lows[index] < lows[index + 1:index + right_bars + 1].min()

        # Ignore outside bars that qualify as both a swing high and a swing low.
        if is_high == is_low:
            continue

        raw.append(
            Pivot(
                index=index,
                kind="H" if is_high else "L",
                price=float(highs[index] if is_high else lows[index]),
            )
        )

    alternating: list[Pivot] = []
    for point in raw:
        if not alternating:
            alternating.append(point)
            continue

        previous = alternating[-1]
        if point.kind == previous.kind:
            more_extreme = (
                point.price > previous.price
                if point.kind == "H"
                else point.price < previous.price
            )
            if more_extreme:
                alternating[-1] = point
            continue

        swing_pct = abs(point.price - previous.price) / previous.price * 100 if previous.price else 0
        if swing_pct >= min_swing_pct:
            alternating.append(point)

    return alternating


def detect_daily_swing_pattern(
    candles: pd.DataFrame,
    *,
    left_bars: int = 3,
    right_bars: int = 3,
    min_swing_pct: float = 1.0,
    min_impulse_pct: float = 3.0,
    min_retracement_pct: float = 10.0,
    max_retracement_pct: float = 90.0,
    max_setup_age_bars: int = 60,
) -> dict[str, object] | None:
    """
    Detect a confirmed bullish swing sequence:

        Swing Low 1 -> Swing High 1 -> Higher Swing Low 2
        followed by bullish recovery and/or a higher high.

    Pivots only become visible after right_bars future candles have formed.
    Since the caller passes data ending on the requested scan date, the
    detector does not use candles after that date.
    """
    required = {"Open", "High", "Low", "Close", "Volume"}
    if candles is None or candles.empty or not required.issubset(candles.columns):
        return None

    frame = candles.copy().sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    if len(frame) < left_bars + right_bars + 8:
        return None

    pivots = _confirmed_pivots(
        frame,
        left_bars=left_bars,
        right_bars=right_bars,
        min_swing_pct=min_swing_pct,
    )
    if len(pivots) < 3:
        return None

    last_close = float(frame["Close"].iloc[-1])
    last_low = float(frame["Low"].iloc[-1])
    last_open = float(frame["Open"].iloc[-1])
    previous_close = float(frame["Close"].iloc[-2])
    current_index = len(frame) - 1

    candidates: list[tuple[Pivot, Pivot, Pivot]] = []
    for index in range(len(pivots) - 2):
        low_1, high_1, low_2 = pivots[index:index + 3]
        if (low_1.kind, high_1.kind, low_2.kind) != ("L", "H", "L"):
            continue
        if not (low_1.index < high_1.index < low_2.index):
            continue
        if low_2.price <= low_1.price:
            continue

        impulse_pct = (high_1.price - low_1.price) / low_1.price * 100
        if impulse_pct < min_impulse_pct:
            continue

        retracement_pct = (high_1.price - low_2.price) / (high_1.price - low_1.price) * 100
        if not min_retracement_pct <= retracement_pct <= max_retracement_pct:
            continue

        if current_index - low_2.index > max_setup_age_bars:
            continue

        candidates.append((low_1, high_1, low_2))

    if not candidates:
        return None

    # Use the most recent valid higher-low base.
    low_1, high_1, low_2 = candidates[-1]

    # A break below the higher-low pivot invalidates this setup.
    lows_after_higher_low = frame["Low"].iloc[low_2.index + 1:]
    if last_close < low_2.price or (not lows_after_higher_low.empty and float(lows_after_higher_low.min()) < low_2.price):
        return None

    higher_low_pct = (low_2.price - low_1.price) / low_1.price * 100
    impulse_pct = (high_1.price - low_1.price) / low_1.price * 100
    retracement_pct = (high_1.price - low_2.price) / (high_1.price - low_1.price) * 100

    higher_highs = [
        point
        for point in pivots
        if point.kind == "H"
        and point.index > low_2.index
        and point.price > high_1.price
    ]
    higher_high = higher_highs[-1] if higher_highs else None
    higher_high_pct = (
        (higher_high.price - high_1.price) / high_1.price * 100
        if higher_high is not None
        else 0.0
    )

    breakout_level = higher_high.price if higher_high is not None else high_1.price
    if last_close > breakout_level:
        stage = "Breakout Confirmed"
    elif higher_high is not None:
        stage = "Higher High + Higher Low"
    elif last_close > last_open and last_close > previous_close:
        stage = "Bullish Recovery"
    else:
        stage = "Higher-Low Forming"

    index = frame.index
    pivot_points = [
        {"kind": "L", "date": index[low_1.index].date().isoformat(), "price": low_1.price},
        {"kind": "H", "date": index[high_1.index].date().isoformat(), "price": high_1.price},
        {"kind": "L", "date": index[low_2.index].date().isoformat(), "price": low_2.price},
    ]
    if higher_high is not None:
        pivot_points.append(
            {
                "kind": "H",
                "date": index[higher_high.index].date().isoformat(),
                "price": higher_high.price,
            }
        )

    return {
        "pattern_name": "Bullish Swing Structure (HH + HL)",
        "pattern_stage": stage,
        "close_price": last_close,
        "impulse_gain_pct": round(impulse_pct, 2),
        "higher_low_pct": round(higher_low_pct, 2),
        "higher_high_pct": round(higher_high_pct, 2),
        "retracement_pct": round(retracement_pct, 2),
        "swing_low_1": round(low_1.price, 2),
        "impulse_high": round(high_1.price, 2),
        "higher_low": round(low_2.price, 2),
        "higher_high": round(higher_high.price, 2) if higher_high else None,
        "breakout_level": round(breakout_level, 2),
        "pivot_points": pivot_points,
    }
