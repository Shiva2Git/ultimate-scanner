from __future__ import annotations

from typing import Any

import pandas as pd

VWAP_STRATEGY = "VWAP Pullback Continuation"
BREAKOUT_STRATEGY = "Impulse and Consolidation Breakout"

STRATEGY_KEYS = {
    VWAP_STRATEGY: "VWAP_PULLBACK_CONTINUATION",
    BREAKOUT_STRATEGY: "IMPULSE_CONSOLIDATION_BREAKOUT",
}


def _number(row: pd.Series, key: str) -> float:
    value = row.get(key)
    if pd.isna(value):
        return float("nan")
    return float(value)


def _has_valid_indicators(frame: pd.DataFrame, minimum_rows: int = 22) -> bool:
    if len(frame) < minimum_rows:
        return False
    required = ["EMA9", "EMA20", "VWAP", "ATR14", "AVG_VOLUME20", "BODY_PCT"]
    latest = frame.iloc[-1]
    return all(pd.notna(latest.get(column)) for column in required)


def _volume_ratio_ok(row: pd.Series, minimum_ratio: float) -> bool:
    ratio = _number(row, "REL_VOLUME")
    return pd.notna(ratio) and ratio >= minimum_ratio


def _signal(
    *,
    strategy: str,
    side: str,
    row: pd.Series,
    timeframe: str,
    reason: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "Strategy": strategy,
        "Strategy Key": STRATEGY_KEYS[strategy],
        "Side": side,
        "Timeframe": timeframe,
        "Candle Time": pd.Timestamp(row.name).isoformat(),
        "Entry": round(_number(row, "Close"), 2),
        "EMA9": round(_number(row, "EMA9"), 3),
        "EMA20": round(_number(row, "EMA20"), 3),
        "VWAP": round(_number(row, "VWAP"), 3),
        "Volume Ratio": round(_number(row, "REL_VOLUME"), 2),
        "Reason": reason,
    }
    if extra:
        result.update(extra)
    return result


def detect_vwap_pullback_continuation(
    frame: pd.DataFrame,
    *,
    timeframe: str,
    minimum_relative_volume: float = 1.0,
) -> dict[str, Any] | None:
    if not _has_valid_indicators(frame, minimum_rows=23):
        return None

    current = frame.iloc[-1]
    pullback = frame.iloc[-2]
    slope_reference = frame.iloc[-4]
    if pd.Timestamp(current.name).date() != pd.Timestamp(pullback.name).date():
        return None

    atr = _number(pullback, "ATR14")
    pullback_vwap = _number(pullback, "VWAP")
    if not pd.notna(atr) or atr <= 0 or not pd.notna(pullback_vwap):
        return None

    current_close = _number(current, "Close")
    current_open = _number(current, "Open")
    current_ema9 = _number(current, "EMA9")
    current_ema20 = _number(current, "EMA20")
    current_vwap = _number(current, "VWAP")
    previous_ema20 = _number(slope_reference, "EMA20")
    pullback_low = _number(pullback, "Low")
    pullback_high = _number(pullback, "High")
    pullback_close = _number(pullback, "Close")
    pullback_low_zone = pullback_vwap - 0.50 * atr
    pullback_high_zone = pullback_vwap + 0.20 * atr

    long_trend = (
        current_ema9 > current_ema20
        and current_ema20 > previous_ema20
        and current_close > current_vwap
    )
    long_pullback = (
        pullback_low <= pullback_high_zone
        and pullback_low >= pullback_low_zone
        and pullback_close >= pullback_low_zone
    )
    long_confirmation = (
        current_close > current_open
        and current_close > _number(pullback, "High")
        and current_close > current_ema9
        and current_close > current_vwap
        and _volume_ratio_ok(current, minimum_relative_volume)
    )
    if long_trend and long_pullback and long_confirmation:
        return _signal(
            strategy=VWAP_STRATEGY,
            side="BUY",
            row=current,
            timeframe=timeframe,
            reason="EMA9 > EMA20, rising EMA20, VWAP held on pullback and bullish close above pullback high.",
            extra={"Pullback VWAP": round(pullback_vwap, 3)},
        )

    long_downtrend = (
        current_ema9 < current_ema20
        and current_ema20 < previous_ema20
        and current_close < current_vwap
    )
    short_pullback = (
        pullback_high >= pullback_vwap - 0.20 * atr
        and pullback_high <= pullback_vwap + 0.50 * atr
        and pullback_close <= pullback_vwap + 0.50 * atr
    )
    short_confirmation = (
        current_close < current_open
        and current_close < _number(pullback, "Low")
        and current_close < current_ema9
        and current_close < current_vwap
        and _volume_ratio_ok(current, minimum_relative_volume)
    )
    if long_downtrend and short_pullback and short_confirmation:
        return _signal(
            strategy=VWAP_STRATEGY,
            side="SELL",
            row=current,
            timeframe=timeframe,
            reason="EMA9 < EMA20, falling EMA20, VWAP rejected on pullback and bearish close below pullback low.",
            extra={"Pullback VWAP": round(pullback_vwap, 3)},
        )

    return None


def _valid_impulse(
    candle: pd.Series,
    *,
    side: str,
    minimum_body_pct: float,
    minimum_body_atr: float,
    minimum_relative_volume: float,
) -> bool:
    body_pct = _number(candle, "BODY_PCT")
    body = abs(_number(candle, "Close") - _number(candle, "Open"))
    atr = _number(candle, "ATR14")
    range_value = _number(candle, "RANGE")
    if not all(pd.notna(value) for value in (body_pct, body, atr, range_value)):
        return False
    if atr <= 0 or range_value <= 0:
        return False
    if body_pct < minimum_body_pct or body < minimum_body_atr * atr:
        return False
    if not _volume_ratio_ok(candle, minimum_relative_volume):
        return False
    if side == "BUY":
        return _number(candle, "Close") > _number(candle, "Open")
    return _number(candle, "Close") < _number(candle, "Open")


def detect_impulse_consolidation_breakout(
    frame: pd.DataFrame,
    *,
    timeframe: str,
    minimum_impulse_body_pct: float = 60.0,
    minimum_impulse_body_atr: float = 0.8,
    maximum_consolidation_bars: int = 5,
    maximum_consolidation_body_pct: float = 50.0,
    maximum_consolidation_range_ratio: float = 0.75,
    minimum_relative_volume: float = 1.2,
) -> dict[str, Any] | None:
    if not _has_valid_indicators(frame, minimum_rows=25):
        return None

    current = frame.iloc[-1]
    current_close = _number(current, "Close")
    current_open = _number(current, "Open")
    current_ema9 = _number(current, "EMA9")
    current_ema20 = _number(current, "EMA20")
    current_vwap = _number(current, "VWAP")
    current_body_pct = _number(current, "BODY_PCT")
    if not all(pd.notna(value) for value in (
        current_close, current_open, current_ema9,
        current_ema20, current_vwap, current_body_pct,
    )):
        return None

    long_trend = current_ema9 > current_ema20 and current_close > current_vwap
    short_trend = current_ema9 < current_ema20 and current_close < current_vwap

    for consolidation_count in range(1, maximum_consolidation_bars + 1):
        impulse_position = len(frame) - consolidation_count - 2
        if impulse_position < 20:
            continue

        impulse = frame.iloc[impulse_position]
        consolidation = frame.iloc[
            impulse_position + 1 : len(frame) - 1
        ]
        if len(consolidation) != consolidation_count:
            continue

        selected_session = pd.Timestamp(current.name).date()
        if pd.Timestamp(impulse.name).date() != selected_session:
            continue
        if any(pd.Timestamp(value).date() != selected_session for value in consolidation.index):
            continue

        impulse_range = _number(impulse, "RANGE")
        impulse_midpoint = (
            _number(impulse, "High") + _number(impulse, "Low")
        ) / 2.0
        if not pd.notna(impulse_range) or impulse_range <= 0:
            continue

        consolidation_ranges = consolidation["RANGE"].astype(float)
        consolidation_bodies = consolidation["BODY_PCT"].astype(float)
        if consolidation_ranges.isna().any() or consolidation_bodies.isna().any():
            continue
        if (consolidation_ranges > maximum_consolidation_range_ratio * impulse_range).any():
            continue
        if (consolidation_bodies > maximum_consolidation_body_pct).any():
            continue

        consolidation_high = float(consolidation["High"].max())
        consolidation_low = float(consolidation["Low"].min())
        latest_relative_volume_ok = _volume_ratio_ok(
            current, minimum_relative_volume
        )
        if not latest_relative_volume_ok or current_body_pct < 50.0:
            continue

        buy_impulse = _valid_impulse(
            impulse,
            side="BUY",
            minimum_body_pct=minimum_impulse_body_pct,
            minimum_body_atr=minimum_impulse_body_atr,
            minimum_relative_volume=minimum_relative_volume,
        )
        if (
            long_trend
            and buy_impulse
            and (consolidation["Low"] >= impulse_midpoint * 0.999).all()
            and (consolidation["High"] < _number(impulse, "High")).all()
            and current_close > current_open
            and current_close > consolidation_high
            and current_close > current_ema9
        ):
            return _signal(
                strategy=BREAKOUT_STRATEGY,
                side="BUY",
                row=current,
                timeframe=timeframe,
                reason="Strong bullish impulse, controlled consolidation and bullish close above the consolidation high with relative volume.",
                extra={
                    "Consolidation Bars": consolidation_count,
                    "Breakout Level": round(consolidation_high, 3),
                    "Impulse Date": pd.Timestamp(impulse.name).isoformat(),
                },
            )

        sell_impulse = _valid_impulse(
            impulse,
            side="SELL",
            minimum_body_pct=minimum_impulse_body_pct,
            minimum_body_atr=minimum_impulse_body_atr,
            minimum_relative_volume=minimum_relative_volume,
        )
        if (
            short_trend
            and sell_impulse
            and (consolidation["High"] <= impulse_midpoint * 1.001).all()
            and (consolidation["Low"] > _number(impulse, "Low")).all()
            and current_close < current_open
            and current_close < consolidation_low
            and current_close < current_ema9
        ):
            return _signal(
                strategy=BREAKOUT_STRATEGY,
                side="SELL",
                row=current,
                timeframe=timeframe,
                reason="Strong bearish impulse, controlled consolidation and bearish close below the consolidation low with relative volume.",
                extra={
                    "Consolidation Bars": consolidation_count,
                    "Breakout Level": round(consolidation_low, 3),
                    "Impulse Date": pd.Timestamp(impulse.name).isoformat(),
                },
            )

    return None


def evaluate_intraday_strategies(
    frame: pd.DataFrame,
    *,
    timeframe: str,
    enabled_strategies: list[str],
) -> list[dict[str, Any]]:
    signals: list[dict[str, Any]] = []
    if VWAP_STRATEGY in enabled_strategies:
        signal = detect_vwap_pullback_continuation(
            frame,
            timeframe=timeframe,
        )
        if signal:
            signals.append(signal)

    if BREAKOUT_STRATEGY in enabled_strategies:
        signal = detect_impulse_consolidation_breakout(
            frame,
            timeframe=timeframe,
        )
        if signal:
            signals.append(signal)

    return signals
