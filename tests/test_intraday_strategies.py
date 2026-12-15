from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from markets.nse.intraday_indicators import add_intraday_indicators
from markets.nse.intraday_strategies import (
    BREAKOUT_STRATEGY,
    COMBINED_STRATEGY,
    COMBINED_STRATEGY_KEY,
    VWAP_STRATEGY,
    detect_impulse_consolidation_breakout,
    detect_impulse_consolidation_pattern,
    detect_vwap_pullback_continuation,
    evaluate_intraday_strategies,
)


def make_indicator_frame(rows: int = 30) -> pd.DataFrame:
    index = pd.date_range(
        "2026-12-15 09:15",
        periods=rows,
        freq="5min",
        tz="Asia/Kolkata",
    )
    frame = pd.DataFrame(
        {
            "Open": [100.0] * rows,
            "High": [100.5] * rows,
            "Low": [99.5] * rows,
            "Close": [100.2] * rows,
            "Volume": [1000] * rows,
            "EMA9": [101.0] * rows,
            "EMA20": [100.0] * rows,
            "VWAP": [99.0] * rows,
            "ATR14": [1.0] * rows,
            "AVG_VOLUME20": [1000.0] * rows,
            "BODY_PCT": [20.0] * rows,
            "RANGE": [1.0] * rows,
            "REL_VOLUME": [1.0] * rows,
        },
        index=index,
    )
    return frame


class IntradayIndicatorTests(unittest.TestCase):
    def test_vwap_resets_for_each_session(self) -> None:
        index = pd.DatetimeIndex(
            [
                "2026-12-14 09:15",
                "2026-12-14 09:20",
                "2026-12-15 09:15",
                "2026-12-15 09:20",
            ],
            tz="Asia/Kolkata",
        )
        candles = pd.DataFrame(
            {
                "Open": [10, 10, 20, 20],
                "High": [10, 10, 20, 20],
                "Low": [10, 10, 20, 20],
                "Close": [10, 10, 20, 20],
                "Volume": [100, 100, 100, 100],
            },
            index=index,
        )

        result = add_intraday_indicators(candles)

        self.assertAlmostEqual(float(result["VWAP"].iloc[0]), 10.0)
        self.assertAlmostEqual(float(result["VWAP"].iloc[1]), 10.0)
        self.assertAlmostEqual(float(result["VWAP"].iloc[2]), 20.0)
        self.assertAlmostEqual(float(result["VWAP"].iloc[3]), 20.0)
        self.assertEqual(result["SESSION_VOLUME"].tolist(), [100, 200, 100, 200])


class CombinedStrategyTests(unittest.TestCase):
    def test_either_or_both_setup_paths_return_one_combined_buy_signal(self) -> None:
        base = {
            "Side": "BUY",
            "Timeframe": "5m",
            "Candle Time": "2026-12-15T12:00:00+05:30",
            "Entry": 100.0,
            "EMA9": 99.0,
            "EMA20": 98.0,
            "VWAP": 98.5,
            "Volume Ratio": 1.4,
        }
        vwap = {
            **base,
            "Strategy": VWAP_STRATEGY,
            "Strategy Key": "VWAP_PULLBACK_CONTINUATION",
            "Reason": "VWAP pullback confirmed.",
        }
        breakout = {
            **base,
            "Strategy": BREAKOUT_STRATEGY,
            "Strategy Key": "IMPULSE_CONSOLIDATION_BREAKOUT",
            "Reason": "Impulse consolidation breakout confirmed.",
            "Consolidation Bars": 2,
        }

        with patch(
            "markets.nse.intraday_strategies.detect_vwap_pullback_continuation",
            return_value=vwap,
        ), patch(
            "markets.nse.intraday_strategies.detect_impulse_consolidation_breakout",
            return_value=breakout,
        ):
            signals = evaluate_intraday_strategies(
                make_indicator_frame(),
                timeframe="5m",
                enabled_strategies=[COMBINED_STRATEGY],
            )

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["Strategy"], COMBINED_STRATEGY)
        self.assertEqual(signals[0]["Strategy Key"], COMBINED_STRATEGY_KEY)
        self.assertEqual(
            signals[0]["Setup"],
            f"{VWAP_STRATEGY} + {BREAKOUT_STRATEGY}",
        )
        self.assertEqual(signals[0]["Consolidation Bars"], 2)
        self.assertEqual(signals[0]["Side"], "BUY")


class VWAPPullbackTests(unittest.TestCase):
    def test_detects_bullish_vwap_pullback_continuation(self) -> None:
        frame = make_indicator_frame()
        frame.iloc[-4, frame.columns.get_loc("EMA20")] = 99.8

        frame.iloc[-2, frame.columns.get_loc("Open")] = 99.5
        frame.iloc[-2, frame.columns.get_loc("High")] = 100.4
        frame.iloc[-2, frame.columns.get_loc("Low")] = 98.8
        frame.iloc[-2, frame.columns.get_loc("Close")] = 99.2
        frame.iloc[-2, frame.columns.get_loc("VWAP")] = 99.0
        frame.iloc[-2, frame.columns.get_loc("ATR14")] = 1.0

        frame.iloc[-1, frame.columns.get_loc("Open")] = 99.8
        frame.iloc[-1, frame.columns.get_loc("High")] = 101.5
        frame.iloc[-1, frame.columns.get_loc("Low")] = 99.5
        frame.iloc[-1, frame.columns.get_loc("Close")] = 101.0
        frame.iloc[-1, frame.columns.get_loc("EMA9")] = 100.5
        frame.iloc[-1, frame.columns.get_loc("EMA20")] = 100.0
        frame.iloc[-1, frame.columns.get_loc("VWAP")] = 99.3
        frame.iloc[-1, frame.columns.get_loc("REL_VOLUME")] = 1.3

        signal = detect_vwap_pullback_continuation(frame, timeframe="5m")

        self.assertIsNotNone(signal)
        self.assertEqual(signal["Strategy"], VWAP_STRATEGY)
        self.assertEqual(signal["Side"], "BUY")

    def test_rejects_vwap_pullback_if_pullback_candle_is_from_prior_session(self) -> None:
        frame = make_indicator_frame()
        new_index = list(frame.index)
        new_index[-2] = new_index[-2] - pd.Timedelta(days=1)
        frame.index = pd.DatetimeIndex(new_index)

        signal = detect_vwap_pullback_continuation(frame, timeframe="5m")

        self.assertIsNone(signal)

    def test_ignores_bearish_vwap_pullback(self) -> None:
        frame = make_indicator_frame()
        frame.iloc[-4, frame.columns.get_loc("EMA20")] = 99.2

        frame.iloc[-2, frame.columns.get_loc("Open")] = 100.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 100.2
        frame.iloc[-2, frame.columns.get_loc("Low")] = 99.0
        frame.iloc[-2, frame.columns.get_loc("Close")] = 99.9
        frame.iloc[-2, frame.columns.get_loc("VWAP")] = 100.0
        frame.iloc[-2, frame.columns.get_loc("ATR14")] = 1.0

        frame.iloc[-1, frame.columns.get_loc("Open")] = 100.0
        frame.iloc[-1, frame.columns.get_loc("High")] = 100.2
        frame.iloc[-1, frame.columns.get_loc("Low")] = 97.5
        frame.iloc[-1, frame.columns.get_loc("Close")] = 98.0
        frame.iloc[-1, frame.columns.get_loc("EMA9")] = 98.8
        frame.iloc[-1, frame.columns.get_loc("EMA20")] = 99.0
        frame.iloc[-1, frame.columns.get_loc("VWAP")] = 99.5
        frame.iloc[-1, frame.columns.get_loc("REL_VOLUME")] = 1.3

        signal = detect_vwap_pullback_continuation(frame, timeframe="5m")

        self.assertIsNone(signal)


class ImpulseBreakoutTests(unittest.TestCase):
    def make_breakout_frame(self) -> pd.DataFrame:
        frame = make_indicator_frame()
        frame["EMA9"] = 106.0
        frame["EMA20"] = 104.0
        frame["VWAP"] = 103.0
        frame.iloc[-1, frame.columns.get_loc("EMA9")] = 105.5
        frame["ATR14"] = 3.0
        frame["REL_VOLUME"] = 1.5

        frame.iloc[-3, frame.columns.get_loc("Open")] = 100.0
        frame.iloc[-3, frame.columns.get_loc("High")] = 105.5
        frame.iloc[-3, frame.columns.get_loc("Low")] = 99.5
        frame.iloc[-3, frame.columns.get_loc("Close")] = 104.0
        frame.iloc[-3, frame.columns.get_loc("RANGE")] = 6.0
        frame.iloc[-3, frame.columns.get_loc("BODY_PCT")] = 66.67

        frame.iloc[-2, frame.columns.get_loc("Open")] = 104.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 105.0
        frame.iloc[-2, frame.columns.get_loc("Low")] = 103.5
        frame.iloc[-2, frame.columns.get_loc("Close")] = 104.6
        frame.iloc[-2, frame.columns.get_loc("RANGE")] = 1.5
        frame.iloc[-2, frame.columns.get_loc("BODY_PCT")] = 40.0

        frame.iloc[-1, frame.columns.get_loc("Open")] = 104.8
        frame.iloc[-1, frame.columns.get_loc("High")] = 106.5
        frame.iloc[-1, frame.columns.get_loc("Low")] = 104.5
        frame.iloc[-1, frame.columns.get_loc("Close")] = 106.0
        frame.iloc[-1, frame.columns.get_loc("RANGE")] = 2.0
        frame.iloc[-1, frame.columns.get_loc("BODY_PCT")] = 60.0
        return frame

    def test_detects_bullish_impulse_consolidation_breakout(self) -> None:
        signal = detect_impulse_consolidation_breakout(
            self.make_breakout_frame(),
            timeframe="5m",
        )

        self.assertIsNotNone(signal)
        self.assertEqual(signal["Strategy"], BREAKOUT_STRATEGY)
        self.assertEqual(signal["Side"], "BUY")
        self.assertEqual(signal["Consolidation Bars"], 1)

    def test_allows_consolidation_wick_below_body_38_2_level_when_close_holds(self) -> None:
        frame = self.make_breakout_frame()
        # Impulse body is 100 -> 104, so its 38.2% retracement is 102.472.
        # The consolidation wick dips below that level, but its close remains above it.
        frame.iloc[-2, frame.columns.get_loc("Open")] = 104.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 105.0
        frame.iloc[-2, frame.columns.get_loc("Low")] = 102.0
        frame.iloc[-2, frame.columns.get_loc("Close")] = 103.0
        frame.iloc[-2, frame.columns.get_loc("RANGE")] = 3.0
        frame.iloc[-2, frame.columns.get_loc("BODY_PCT")] = 33.33

        signal = detect_impulse_consolidation_breakout(frame, timeframe="5m")

        self.assertIsNotNone(signal)
        self.assertAlmostEqual(signal["Impulse 38.2% Body Level"], 102.472, places=3)

    def test_rejects_consolidation_close_below_body_38_2_level(self) -> None:
        frame = self.make_breakout_frame()
        # Impulse body is 100 -> 104; close at 102.4 is below 102.472.
        frame.iloc[-2, frame.columns.get_loc("Open")] = 104.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 105.0
        frame.iloc[-2, frame.columns.get_loc("Low")] = 101.5
        frame.iloc[-2, frame.columns.get_loc("Close")] = 102.4
        frame.iloc[-2, frame.columns.get_loc("RANGE")] = 3.5
        frame.iloc[-2, frame.columns.get_loc("BODY_PCT")] = 45.71

        signal = detect_impulse_consolidation_breakout(frame, timeframe="5m")

        self.assertIsNone(signal)

    def test_requires_close_beyond_consolidation_high(self) -> None:
        frame = self.make_breakout_frame()
        frame.iloc[-1, frame.columns.get_loc("Close")] = 104.9

        signal = detect_impulse_consolidation_breakout(frame, timeframe="5m")

        self.assertIsNone(signal)

    def test_detects_forming_pattern_on_daily_timeframe(self) -> None:
        frame = make_indicator_frame()
        frame.index = pd.date_range(
            "2026-11-04",
            periods=len(frame),
            freq="B",
        )
        frame["EMA9"] = 103.0
        frame["EMA20"] = 102.0
        frame["VWAP"] = 102.5

        frame.iloc[-2, frame.columns.get_loc("Open")] = 100.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 105.0
        frame.iloc[-2, frame.columns.get_loc("Low")] = 99.0
        frame.iloc[-2, frame.columns.get_loc("Close")] = 104.0
        frame.iloc[-2, frame.columns.get_loc("RANGE")] = 6.0
        frame.iloc[-2, frame.columns.get_loc("BODY_PCT")] = 66.67
        frame.iloc[-2, frame.columns.get_loc("ATR14")] = 3.0
        frame.iloc[-2, frame.columns.get_loc("REL_VOLUME")] = 1.5

        frame.iloc[-1, frame.columns.get_loc("Open")] = 104.0
        frame.iloc[-1, frame.columns.get_loc("High")] = 104.8
        frame.iloc[-1, frame.columns.get_loc("Low")] = 103.0
        frame.iloc[-1, frame.columns.get_loc("Close")] = 104.5
        frame.iloc[-1, frame.columns.get_loc("RANGE")] = 1.8
        frame.iloc[-1, frame.columns.get_loc("BODY_PCT")] = 27.78
        frame.iloc[-1, frame.columns.get_loc("EMA9")] = 104.2
        frame.iloc[-1, frame.columns.get_loc("EMA20")] = 103.0
        frame.iloc[-1, frame.columns.get_loc("VWAP")] = 102.5

        pattern = detect_impulse_consolidation_pattern(frame, timeframe="1D")

        self.assertIsNotNone(pattern)
        self.assertEqual(pattern["Pattern Status"], "FORMING")
        self.assertEqual(pattern["Side"], "WATCH")
        self.assertEqual(pattern["Consolidation Bars"], 1)
        self.assertAlmostEqual(pattern["Impulse 38.2% Body Level"], 102.472, places=3)

    def test_detects_forming_pattern_on_hourly_timeframe(self) -> None:
        frame = make_indicator_frame()
        frame["EMA9"] = 103.0
        frame["EMA20"] = 102.0
        frame["VWAP"] = 102.5

        frame.iloc[-2, frame.columns.get_loc("Open")] = 100.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 105.0
        frame.iloc[-2, frame.columns.get_loc("Low")] = 99.0
        frame.iloc[-2, frame.columns.get_loc("Close")] = 104.0
        frame.iloc[-2, frame.columns.get_loc("RANGE")] = 6.0
        frame.iloc[-2, frame.columns.get_loc("BODY_PCT")] = 66.67
        frame.iloc[-2, frame.columns.get_loc("ATR14")] = 3.0
        frame.iloc[-2, frame.columns.get_loc("REL_VOLUME")] = 1.5

        frame.iloc[-1, frame.columns.get_loc("Open")] = 104.0
        frame.iloc[-1, frame.columns.get_loc("High")] = 104.8
        frame.iloc[-1, frame.columns.get_loc("Low")] = 103.0
        frame.iloc[-1, frame.columns.get_loc("Close")] = 104.5
        frame.iloc[-1, frame.columns.get_loc("RANGE")] = 1.8
        frame.iloc[-1, frame.columns.get_loc("BODY_PCT")] = 27.78
        frame.iloc[-1, frame.columns.get_loc("EMA9")] = 104.2
        frame.iloc[-1, frame.columns.get_loc("EMA20")] = 103.0
        frame.iloc[-1, frame.columns.get_loc("VWAP")] = 102.5

        pattern = detect_impulse_consolidation_pattern(frame, timeframe="1h")

        self.assertIsNotNone(pattern)
        self.assertEqual(pattern["Pattern Status"], "FORMING")
        self.assertEqual(pattern["Timeframe"], "1h")

    def test_ignores_bearish_impulse_consolidation_breakout(self) -> None:
        frame = self.make_breakout_frame()
        frame["EMA9"] = 95.0
        frame["EMA20"] = 96.0
        frame["VWAP"] = 98.0
        frame.iloc[-1, frame.columns.get_loc("EMA9")] = 95.0

        frame.iloc[-3, frame.columns.get_loc("Open")] = 100.0
        frame.iloc[-3, frame.columns.get_loc("High")] = 100.5
        frame.iloc[-3, frame.columns.get_loc("Low")] = 95.5
        frame.iloc[-3, frame.columns.get_loc("Close")] = 96.0
        frame.iloc[-3, frame.columns.get_loc("RANGE")] = 5.0
        frame.iloc[-3, frame.columns.get_loc("BODY_PCT")] = 80.0

        frame.iloc[-2, frame.columns.get_loc("Open")] = 96.0
        frame.iloc[-2, frame.columns.get_loc("High")] = 97.0
        frame.iloc[-2, frame.columns.get_loc("Low")] = 95.8
        frame.iloc[-2, frame.columns.get_loc("Close")] = 96.2
        frame.iloc[-2, frame.columns.get_loc("RANGE")] = 1.2
        frame.iloc[-2, frame.columns.get_loc("BODY_PCT")] = 16.67

        frame.iloc[-1, frame.columns.get_loc("Open")] = 95.8
        frame.iloc[-1, frame.columns.get_loc("High")] = 96.0
        frame.iloc[-1, frame.columns.get_loc("Low")] = 94.0
        frame.iloc[-1, frame.columns.get_loc("Close")] = 94.5
        frame.iloc[-1, frame.columns.get_loc("RANGE")] = 2.0
        frame.iloc[-1, frame.columns.get_loc("BODY_PCT")] = 65.0

        signal = detect_impulse_consolidation_breakout(frame, timeframe="5m")

        self.assertIsNone(signal)


if __name__ == "__main__":
    unittest.main()
