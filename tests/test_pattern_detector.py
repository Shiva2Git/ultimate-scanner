from __future__ import annotations

import unittest

import pandas as pd

from markets.nse.pattern_detector import (
    analyze_three_candle_impulse_consolidation,
    detect_three_candle_impulse_consolidation,
)


def make_valid_pattern() -> pd.DataFrame:
    return pd.DataFrame(
        [
            # Candle 1: +4% open-to-close, strong body, small wicks.
            {"Open": 100.0, "High": 105.0, "Low": 99.5, "Close": 104.0, "Volume": 100_000},
            # Candle 2: small-body consolidation, either direction is allowed.
            {"Open": 104.0, "High": 104.3, "Low": 103.5, "Close": 103.7, "Volume": 90_000},
            # Candle 3: small-body consolidation, either direction is allowed.
            {"Open": 103.7, "High": 104.0, "Low": 103.0, "Close": 103.45, "Volume": 85_000},
        ],
        index=pd.to_datetime(["2026-12-11", "2026-12-14", "2026-12-15"]),
    )


class ThreeCandlePatternTests(unittest.TestCase):
    def test_accepts_valid_three_candle_pattern(self) -> None:
        result = detect_three_candle_impulse_consolidation(make_valid_pattern())
        self.assertIsNotNone(result)
        self.assertEqual(result["pattern_stage"], "Three-Candle Pattern Formed")
        self.assertEqual(result["candle_1_gain_pct"], 4.0)
        self.assertEqual(result["candle_1_date"], "2026-12-11")
        self.assertEqual(result["candle_3_date"], "2026-12-15")

    def test_reports_all_failed_conditions_for_impulse(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[0, frame.columns.get_loc("Close")] = 102.9
        pattern, failures = analyze_three_candle_impulse_consolidation(frame)
        self.assertIsNone(pattern)
        self.assertIn("Candle 1: gain below 3%", failures)

    def test_accepts_bullish_candle_two(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[1, frame.columns.get_loc("Close")] = 104.1
        pattern, failures = analyze_three_candle_impulse_consolidation(frame)
        self.assertIsNotNone(pattern)
        self.assertEqual(failures, [])

    def test_accepts_bullish_candle_three(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[2, frame.columns.get_loc("Close")] = 103.8
        pattern, failures = analyze_three_candle_impulse_consolidation(frame)
        self.assertIsNotNone(pattern)
        self.assertEqual(failures, [])

    def test_accepts_mixed_direction_consolidation(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[1, frame.columns.get_loc("Close")] = 104.1
        frame.iloc[2, frame.columns.get_loc("Close")] = 103.45
        pattern, failures = analyze_three_candle_impulse_consolidation(frame)
        self.assertIsNotNone(pattern)
        self.assertEqual(failures, [])

    def test_accepts_both_consolidation_candles_bullish(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[1, frame.columns.get_loc("Close")] = 104.1
        frame.iloc[2, frame.columns.get_loc("Close")] = 103.8
        pattern, failures = analyze_three_candle_impulse_consolidation(frame)
        self.assertIsNotNone(pattern)
        self.assertEqual(failures, [])

    def test_rejects_doji_consolidation_candle(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[1, frame.columns.get_loc("Close")] = frame.iloc[1]["Open"]
        pattern, failures = analyze_three_candle_impulse_consolidation(frame)
        self.assertIsNone(pattern)
        self.assertIn("Candle 2: must be bullish or bearish, not a doji", failures)

    def test_rejects_impulse_below_three_percent(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[0, frame.columns.get_loc("Close")] = 102.9
        self.assertIsNone(detect_three_candle_impulse_consolidation(frame))

    def test_rejects_impulse_above_five_percent(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[0, frame.columns.get_loc("Close")] = 105.1
        frame.iloc[0, frame.columns.get_loc("High")] = 106.0
        self.assertIsNone(detect_three_candle_impulse_consolidation(frame))

    def test_detector_accepts_bullish_second_candle(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[1, frame.columns.get_loc("Close")] = 104.1
        self.assertIsNotNone(detect_three_candle_impulse_consolidation(frame))

    def test_detector_accepts_bullish_third_candle(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[2, frame.columns.get_loc("Close")] = 103.8
        self.assertIsNotNone(detect_three_candle_impulse_consolidation(frame))

    def test_rejects_large_second_candle_body(self) -> None:
        frame = make_valid_pattern()
        frame.iloc[1, frame.columns.get_loc("Close")] = 103.0
        self.assertIsNone(detect_three_candle_impulse_consolidation(frame))

    def test_requires_three_daily_candles(self) -> None:
        frame = make_valid_pattern().tail(2)
        self.assertIsNone(detect_three_candle_impulse_consolidation(frame))


if __name__ == "__main__":
    unittest.main()
