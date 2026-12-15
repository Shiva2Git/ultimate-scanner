from __future__ import annotations

import unittest
from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd

from markets.nse.intraday_scanner import scan_intraday_universe
from markets.nse.intraday_strategies import COMBINED_STRATEGY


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
