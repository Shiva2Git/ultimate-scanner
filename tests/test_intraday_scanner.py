from __future__ import annotations

import unittest
from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from markets.nse.intraday_scanner import scan_intraday_universe
from markets.nse.intraday_strategies import COMBINED_STRATEGY


class MultiTimeframePatternScannerTests(unittest.TestCase):
    def make_daily_history(self) -> pd.DataFrame:
        index = pd.date_range(
            end="2026-12-15",
            periods=35,
            freq="B",
        )
        return pd.DataFrame(
            {
                "Open": [100.0] * len(index),
                "High": [101.0] * len(index),
                "Low": [99.0] * len(index),
                "Close": [100.2] * len(index),
                "Volume": [25000] * len(index),
            },
            index=index,
        )

    def make_hourly_history(self) -> pd.DataFrame:
        sessions = pd.bdate_range(end="2026-12-15", periods=5)
        timestamps = [
            pd.Timestamp(f"{session.date()} {clock}", tz="Asia/Kolkata")
            for session in sessions
            for clock in ["09:15", "10:15", "11:15", "12:15", "13:15", "14:15"]
        ]
        index = pd.DatetimeIndex(timestamps)
        return pd.DataFrame(
            {
                "Open": [100.0] * len(index),
                "High": [101.0] * len(index),
                "Low": [99.0] * len(index),
                "Close": [100.2] * len(index),
                "Volume": [5000] * len(index),
            },
            index=index,
        )

    def test_daily_scan_uses_daily_data_provider(self) -> None:
        with patch(
            "markets.nse.intraday_scanner.fetch_daily_ohlcv_batch",
            return_value=({"TEST": self.make_daily_history()}, {}),
        ) as fetcher:
            matches, stats = scan_intraday_universe(
                ["TEST"],
                date(2026, 12, 15),
                timeframe="1D",
                enabled_strategies=[],
                min_price=1.0,
                max_price=1000.0,
                min_daily_volume=20_000,
                pattern_watchlist=True,
                now=datetime(2026, 12, 15, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
            )

        self.assertEqual(fetcher.call_count, 1)
        self.assertEqual(matches, [])
        self.assertEqual(stats["counts"]["no_signal"], 1)
        self.assertEqual(stats["minimum_daily_volume"], 20_000)

    def test_hourly_scan_uses_hourly_intraday_data(self) -> None:
        with patch(
            "markets.nse.intraday_scanner.fetch_intraday_ohlcv_batch",
            return_value=({"TEST": self.make_hourly_history()}, {}),
        ) as fetcher:
            matches, stats = scan_intraday_universe(
                ["TEST"],
                date(2026, 12, 15),
                timeframe="1h",
                enabled_strategies=[],
                min_price=1.0,
                max_price=1000.0,
                min_daily_volume=20_000,
                pattern_watchlist=True,
                now=datetime(2026, 12, 15, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
            )

        self.assertEqual(fetcher.call_count, 1)
        self.assertEqual(fetcher.call_args.kwargs["interval"], "1h")
        self.assertEqual(matches, [])
        self.assertEqual(stats["counts"]["no_signal"], 1)


class IntradayVolumeFilterTests(unittest.TestCase):
    def make_session(self, volume_per_bar: int) -> pd.DataFrame:
        index = pd.date_range(
            "2026-12-15 09:15",
            periods=30,
            freq="5min",
            tz="Asia/Kolkata",
        )
        return pd.DataFrame(
            {
                "Open": [100.0] * len(index),
                "High": [101.0] * len(index),
                "Low": [99.5] * len(index),
                "Close": [100.2] * len(index),
                "Volume": [volume_per_bar] * len(index),
            },
            index=index,
        )

    def scan(self, candles: pd.DataFrame):
        with patch(
            "markets.nse.intraday_scanner.fetch_intraday_ohlcv_batch",
            return_value=({"TEST": candles}, {}),
        ):
            return scan_intraday_universe(
                ["TEST"],
                date(2026, 12, 15),
                timeframe="5m",
                enabled_strategies=[COMBINED_STRATEGY],
                min_price=1.0,
                max_price=1000.0,
                min_daily_volume=20_000,
                now=datetime(
                    2026, 12, 15, 16, 0, tzinfo=ZoneInfo("Asia/Kolkata")
                ),
            )

    def test_rejects_session_volume_below_20000_shares(self) -> None:
        matches, stats = self.scan(self.make_session(500))

        self.assertEqual(matches, [])
        self.assertEqual(stats["counts"]["volume_filter"], 1)
        self.assertEqual(stats["minimum_daily_volume"], 20_000)

    def test_allows_session_volume_at_or_above_20000_shares(self) -> None:
        matches, stats = self.scan(self.make_session(1000))

        self.assertEqual(stats["counts"]["volume_filter"], 0)
        self.assertEqual(stats["counts"]["no_signal"], 1)
        self.assertEqual(matches, [])


if __name__ == "__main__":
    unittest.main()
