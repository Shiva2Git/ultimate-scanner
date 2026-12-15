from __future__ import annotations

from typing import Any

import pandas as pd

VWAP_STRATEGY = "VWAP Pullback Continuation"
BREAKOUT_STRATEGY = "Impulse and Consolidation Breakout"
COMBINED_STRATEGY = "Combined VWAP Pullback + Impulse Breakout"
COMBINED_STRATEGY_KEY = "COMBINED_VWAP_IMPULSE_BUY"

STRATEGY_KEYS = {
    VWAP_STRATEGY: "VWAP_PULLBACK_CONTINUATION",
    BREAKOUT_STRATEGY: "IMPULSE_CONSOLIDATION_BREAKOUT",
}


def _number(row: pd.Series, key: str) -> float:
    value = row.get(key)
    if pd.isna(value):
        return float("nan")
    return float(value)


def _is_daily_timeframe(timeframe: str) -> bool:
    return timeframe.upper() in {"1D", "1DAY", "1DAYS"}


def _has_valid_indicators(
    frame: pd.DataFrame,
    minimum_rows: int = 22,
    *,
    timeframe: str | None = None,
) -> bool:
    if len(frame) < minimum_rows:
        return False
    required = ["EMA9", "EMA20", "ATR14", "AVG_VOLUME20", "BODY_PCT"]
    if timeframe is None or not _is_daily_timeframe(timeframe):
        required.append("VWAP")
    latest = frame.iloc[-1]
    return all(pd.notna(latest.get(column)) for column in required)


def _bullish_trend_ok(
    row: pd.Series,
    *,
    timeframe: str,
) -> bool:
    close = _number(row, "Close")
    ema9 = _number(row, "EMA9")
    ema20 = _number(row, "EMA20")
    if not all(pd.notna(value) for value in (close, ema9, ema20)):
        return False
    if not (ema9 > ema20 and close > ema9):
        return False
    if _is_daily_timeframe(timeframe):
        return True
    vwap = _number(row, "VWAP")
    return pd.notna(vwap) and close > vwap


def _volume_ratio_ok(row: pd.Series, minimum_ratio: float) -> bool:
    ratio = _number(row, "REL_VOLUME")
    return pd.notna(ratio) and ratio >= minimum_ratio


def _buy_signal(
    *,
    strategy: str,
    row: pd.Series,
    timeframe: str,
    reason: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "Strategy": strategy,
        "Strategy Key": STRATEGY_KEYS[strategy],
        "Side": "BUY",
        "Timeframe": timeframe,
        "Candle Time": pd.Timestamp(row.name).isoformat(),
        "Entry": round(_number(row, "Close"), 2),
        "EMA9": round(_number(row, "EMA9"), 3),
        "EMA20": round(_number(row, "EMA20"), 3),
        "VWAP": (
            None
            if _is_daily_timeframe(timeframe)
            else round(_number(row, "VWAP"), 3)
        ),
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
    """Detect BUY-only VWAP pullback continuation after a bullish trend pullback."""
    if _is_daily_timeframe(timeframe):
        return None
    if not _has_valid_indicators(frame, minimum_rows=23, timeframe=timeframe):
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
    pullback_close = _number(pullback, "Close")
    pullback_low_zone = pullback_vwap - 0.50 * atr
    pullback_high_zone = pullback_vwap + 0.20 * atr

    bullish_trend = (
        current_ema9 > current_ema20
        and current_ema20 > previous_ema20
        and current_close > current_vwap
    )
    vwap_pullback = (
        pullback_low <= pullback_high_zone
        and pullback_low >= pullback_low_zone
        and pullback_close >= pullback_low_zone
    )
    bullish_confirmation = (
        current_close > current_open
        and current_close > _number(pullback, "High")
        and current_close > current_ema9
        and current_close > current_vwap
        and _volume_ratio_ok(current, minimum_relative_volume)
    )

    if bullish_trend and vwap_pullback and bullish_confirmation:
        return _buy_signal(
            strategy=VWAP_STRATEGY,
            row=current,
            timeframe=timeframe,
            reason="EMA9 > EMA20, EMA20 rising, VWAP held on pullback and bullish close above pullback high.",
            extra={"Pullback VWAP": round(pullback_vwap, 3)},
        )

    return None


def _valid_bullish_impulse(
    candle: pd.Series,
    *,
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
    return _number(candle, "Close") > _number(candle, "Open")


def _multi_flag(frame, timeframe, breakout):
    if len(frame) < 26 or not _bullish_trend_ok(frame.iloc[-1], timeframe=timeframe):
        return None
    current = frame.iloc[-1]
    end = len(frame) - int(breakout)
    for n in range(2, 9):
        base = frame.iloc[end-n:end]
        for k in range(3, 11):
            start = end-n-k
            if start < 20:
                continue
            pole = frame.iloc[start:end-n]
            if timeframe in {"5m", "15m"} and any(t.date() != current.name.date() for t in frame.index[start:]):
                continue
            o, c = float(pole.Open.iloc[0]), float(pole.Close.iloc[-1])
            gain, atr = c-o, float(pole.ATR14.iloc[0])
            high = float(pole.High.max())
            if not (atr > 0 and gain >= 2*atr and c >= high-0.2*gain):
                continue
            if (pole.Close > pole.Open).mean() < 0.6 or not (pole.REL_VOLUME >= 1.2).any():
                continue
            level = c-0.382*gain
            resistance = max(high, float(base.High.max()))
            low = float(base.Low.min())
            if base.Close.min() < level or base.High.max() > high+0.1*atr:
                continue
            if resistance-low > 0.5*gain or base.RANGE.median() > 0.8*pole.RANGE.median():
                continue
            if (base.Close < base.EMA20).any():
                continue
            if breakout and not (current.Close > resistance and current.Close > current.Open and current.BODY_PCT >= 50 and _volume_ratio_ok(current, 1.2)):
                continue
            result = _buy_signal(strategy=BREAKOUT_STRATEGY, row=current, timeframe=timeframe,
                reason="Multi-candle bullish advance and tight high-level base.",
                extra={"Impulse Bars": k, "Consolidation Bars": n, "Breakout Level": round(resistance, 3),
                       "Consolidation Low": round(low, 3), "Impulse 38.2% Body Level": round(level, 3),
                       "Pattern Status": "BREAKOUT" if breakout else "FORMING", "Setup": BREAKOUT_STRATEGY})
            if not breakout:
                result["Side"] = "WATCH"
            return result
    return None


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
    """Detect BUY-only bullish impulse, controlled consolidation and breakout."""
    multi = _multi_flag(frame, timeframe, True)
    if multi is not None:
        return multi
    if not _has_valid_indicators(frame, minimum_rows=25, timeframe=timeframe):
        return None

    current = frame.iloc[-1]
    current_close = _number(current, "Close")
    current_open = _number(current, "Open")
    current_ema9 = _number(current, "EMA9")
    current_ema20 = _number(current, "EMA20")
    current_vwap = _number(current, "VWAP")
    current_body_pct = _number(current, "BODY_PCT")
    required_current_values = [
        current_close,
        current_open,
        current_ema9,
        current_ema20,
        current_body_pct,
    ]
    if not _is_daily_timeframe(timeframe):
        required_current_values.append(current_vwap)
    if not all(pd.notna(value) for value in required_current_values):
        return None

    bullish_trend = _bullish_trend_ok(current, timeframe=timeframe)
    if not bullish_trend:
        return None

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
        if not _is_daily_timeframe(timeframe):
            if pd.Timestamp(impulse.name).date() != selected_session:
                continue
            if any(pd.Timestamp(value).date() != selected_session for value in consolidation.index):
                continue

        impulse_range = _number(impulse, "RANGE")
        impulse_open = _number(impulse, "Open")
        impulse_close = _number(impulse, "Close")
        if (
            not pd.notna(impulse_range)
            or impulse_range <= 0
            or not pd.notna(impulse_open)
            or not pd.notna(impulse_close)
            or impulse_close <= impulse_open
        ):
            continue

        # Measure the 38.2% pullback from the impulse candle's close into
        # its real body (Open -> Close), not from the full High -> Low range.
        impulse_body = impulse_close - impulse_open
        body_38_2_retracement = impulse_close - (impulse_body * 0.382)

        consolidation_ranges = consolidation["RANGE"].astype(float)
        consolidation_bodies = consolidation["BODY_PCT"].astype(float)
        consolidation_closes = consolidation["Close"].astype(float)
        if (
            consolidation_ranges.isna().any()
            or consolidation_bodies.isna().any()
            or consolidation_closes.isna().any()
        ):
            continue
        if (consolidation_ranges > maximum_consolidation_range_ratio * impulse_range).any():
            continue
        if (consolidation_bodies > maximum_consolidation_body_pct).any():
            continue

        consolidation_high = float(consolidation["High"].max())
        if not _volume_ratio_ok(current, minimum_relative_volume):
            continue
        if current_body_pct < 50.0:
            continue

        bullish_impulse = _valid_bullish_impulse(
            impulse,
            minimum_body_pct=minimum_impulse_body_pct,
            minimum_body_atr=minimum_impulse_body_atr,
            minimum_relative_volume=minimum_relative_volume,
        )
        if (
            bullish_impulse
            and (consolidation_closes >= body_38_2_retracement).all()
            and (consolidation["High"] <= _number(impulse, "High")).all()
            and current_close > current_open
            and current_close > consolidation_high
            and current_close > current_ema9
            and (
                _is_daily_timeframe(timeframe)
                or current_close > current_vwap
            )
        ):
            return _buy_signal(
                strategy=BREAKOUT_STRATEGY,
                row=current,
                timeframe=timeframe,
                reason=(
                    "Strong bullish impulse, consolidation closes held above the impulse body's 38.2% retracement, "
                    "and bullish close above consolidation high and EMA9 with relative volume."
                    if _is_daily_timeframe(timeframe)
                    else "Strong bullish impulse, consolidation closes held above the impulse body's 38.2% retracement, and bullish close above consolidation high, EMA9 and VWAP with relative volume."
                ),
                extra={
                    "Consolidation Bars": consolidation_count,
                    "Breakout Level": round(consolidation_high, 3),
                    "Impulse 38.2% Body Level": round(body_38_2_retracement, 3),
                    "Impulse Date": pd.Timestamp(impulse.name).isoformat(),
                },
            )

    return None


def detect_impulse_consolidation_pattern(
    frame: pd.DataFrame,
    *,
    timeframe: str,
    maximum_consolidation_bars: int = 5,
) -> dict[str, Any] | None:
    """Return the latest impulse/base as FORMING or a confirmed BREAKOUT."""
    breakout = detect_impulse_consolidation_breakout(
        frame,
        timeframe=timeframe,
        maximum_consolidation_bars=maximum_consolidation_bars,
    )
    if breakout is not None:
        return {
            **breakout,
            "Pattern Status": "BREAKOUT",
            "Setup": BREAKOUT_STRATEGY,
        }

    multi = _multi_flag(frame, timeframe, False)
    if multi is not None:
        return multi
    if not _has_valid_indicators(frame, minimum_rows=26, timeframe=timeframe):
        return None

    latest = frame.iloc[-1]
    if not _bullish_trend_ok(latest, timeframe=timeframe):
        return None

    for consolidation_count in range(maximum_consolidation_bars, 0, -1):
        impulse_position = len(frame) - consolidation_count - 1
        if impulse_position < 20:
            continue

        impulse = frame.iloc[impulse_position]
        consolidation = frame.iloc[impulse_position + 1 :]
        if len(consolidation) != consolidation_count:
            continue

        selected_session = pd.Timestamp(latest.name).date()
        if not _is_daily_timeframe(timeframe):
            if pd.Timestamp(impulse.name).date() != selected_session:
                continue
            if any(pd.Timestamp(value).date() != selected_session for value in consolidation.index):
                continue

        impulse_open = _number(impulse, "Open")
        impulse_close = _number(impulse, "Close")
        impulse_high = _number(impulse, "High")
        impulse_range = _number(impulse, "RANGE")
        if (
            not all(pd.notna(value) for value in (
                impulse_open, impulse_close, impulse_high, impulse_range
            ))
            or impulse_close <= impulse_open
            or impulse_range <= 0
        ):
            continue

        body_38_2_level = impulse_close - ((impulse_close - impulse_open) * 0.382)
        ranges = pd.to_numeric(consolidation["RANGE"], errors="coerce")
        bodies = pd.to_numeric(consolidation["BODY_PCT"], errors="coerce")
        closes = pd.to_numeric(consolidation["Close"], errors="coerce")
        highs = pd.to_numeric(consolidation["High"], errors="coerce")
        if ranges.isna().any() or bodies.isna().any() or closes.isna().any() or highs.isna().any():
            continue
        if (ranges > 0.75 * impulse_range).any():
            continue
        if (bodies > 50.0).any():
            continue
        if (closes < body_38_2_level).any():
            continue
        if (highs > impulse_high).any():
            continue

        if not _valid_bullish_impulse(
            impulse,
            minimum_body_pct=60.0,
            minimum_body_atr=0.8,
            minimum_relative_volume=1.2,
        ):
            continue

        consolidation_high = float(highs.max())
        consolidation_low = float(pd.to_numeric(consolidation["Low"], errors="coerce").min())
        latest_close = _number(latest, "Close")
        return {
            "Strategy": BREAKOUT_STRATEGY,
            "Strategy Key": STRATEGY_KEYS[BREAKOUT_STRATEGY],
            "Setup": BREAKOUT_STRATEGY,
            "Pattern Status": "FORMING",
            "Side": "WATCH",
            "Timeframe": timeframe,
            "Candle Time": pd.Timestamp(latest.name).isoformat(),
            "Entry": round(latest_close, 2),
            "EMA9": round(_number(latest, "EMA9"), 3),
            "EMA20": round(_number(latest, "EMA20"), 3),
            "VWAP": (
                round(_number(latest, "VWAP"), 3)
                if not _is_daily_timeframe(timeframe)
                else None
            ),
            "Volume Ratio": round(_number(latest, "REL_VOLUME"), 2),
            "Consolidation Bars": consolidation_count,
            "Breakout Level": round(consolidation_high, 3),
            "Consolidation Low": round(consolidation_low, 3),
            "Impulse 38.2% Body Level": round(body_38_2_level, 3),
            "Impulse Open": round(impulse_open, 3),
            "Impulse Close": round(impulse_close, 3),
            "Impulse High": round(impulse_high, 3),
            "Impulse Date": pd.Timestamp(impulse.name).isoformat(),
            "Reason": (
                "Bullish impulse and tight consolidation are present. "
                "All consolidation closes hold above the impulse body's 38.2% retracement; "
                "waiting for a completed close above the consolidation high."
            ),
        }

    return None


def evaluate_intraday_strategies(
    frame: pd.DataFrame,
    *,
    timeframe: str,
    enabled_strategies: list[str],
) -> list[dict[str, Any]]:
    """Evaluate the combined BUY strategy, whose two setup paths are alternatives."""
    if COMBINED_STRATEGY in enabled_strategies:
        vwap_signal = detect_vwap_pullback_continuation(
            frame,
            timeframe=timeframe,
        )
        breakout_signal = detect_impulse_consolidation_breakout(
            frame,
            timeframe=timeframe,
        )
        triggered = [
            signal
            for signal in (vwap_signal, breakout_signal)
            if signal is not None
        ]
        if not triggered:
            return []

        # Either setup can trigger the combined strategy. If both trigger on the
        # same candle, return one combined signal rather than duplicate rows.
        result = dict(triggered[0])
        setup_names = [
            signal["Strategy"]
            for signal in triggered
        ]
        result["Strategy"] = COMBINED_STRATEGY
        result["Strategy Key"] = COMBINED_STRATEGY_KEY
        result["Setup"] = " + ".join(setup_names)
        if len(triggered) > 1:
            for key, value in triggered[1].items():
                if key not in {"Strategy", "Strategy Key", "Side", "Timeframe", "Candle Time", "Entry", "EMA9", "EMA20", "VWAP", "Volume Ratio", "Reason"}:
                    result[key] = value
            result["Reason"] = "Both entry paths triggered on this candle. " + " ".join(
                signal["Reason"] for signal in triggered
            )
        return [result]

    # Backward compatibility for callers that still explicitly select a single
    # legacy setup name.
    signals: list[dict[str, Any]] = []
    if VWAP_STRATEGY in enabled_strategies:
        signal = detect_vwap_pullback_continuation(frame, timeframe=timeframe)
        if signal:
            signals.append(signal)
    if BREAKOUT_STRATEGY in enabled_strategies:
        signal = detect_impulse_consolidation_breakout(frame, timeframe=timeframe)
        if signal:
            signals.append(signal)
    return signals
