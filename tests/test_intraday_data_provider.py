from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from markets.nse import intraday_data_provider


def make_batch(tickers: list[str], *, omit_last: bool = False) -> pd.DataFrame:
    index = pd.date_range(
        "2026-12-15 09:15",
        periods=3,
        freq="5min",
        tz="Asia/Kolkata",
    )
    fields = ["Open", "High", "Low", "Close", "Volume"]
    data = {}
    columns = []
    used_tickers = tickers[:-1] if omit_last else tickers
    for number, ticker in enumerate(used_tickers):
        base = 100.0 + number * 10
        for field, value in zip(fields, [base, base + 2, base - 1, base + 1, 5000]):
            key = (ticker, field)
            columns.append(key)
            data[key] = [value, value + 0.5, value + 1]
    frame = pd.DataFrame(data, index=index)
    frame.columns = pd.MultiIndex.from_tuples(columns)
    return frame


class IntradayDataProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        intraday_data_provider.clear_intraday_cache()

    def test_extracts_each_ticker_and_preserves_india_timezone(self) -> None:
        tickers = ["ALPHA.NS", "BETA.NS"]
        raw = make_batch(tickers)
        with patch.object(intraday_data_provider.yf, "download", return_value=raw) as download:
            results, errors = intraday_data_provider.fetch_intraday_ohlcv_batch(
                ["ALPHA", "BETA"],
                interval="5m",
                start="2026-12-08",
                end="2026-12-16",
                batch_size=2,
                cache_ttl_seconds=0,
            )

        self.assertEqual(errors, {})
        self.assertEqual(float(results["ALPHA"]["Open"].iloc[0]), 100.0)
        self.assertEqual(float(results["BETA"]["Open"].iloc[0]), 110.0)
        self.assertEqual(str(results["ALPHA"].index.tz), "Asia/Kolkata")
        self.assertEqual(download.call_count, 1)

    def test_missing_ticker_group_is_empty_not_mixed_data(self) -> None:
        raw = make_batch(["ALPHA.NS", "BETA.NS"], omit_last=True)
        with patch.object(intraday_data_provider.yf, "download", return_value=raw):
            results, errors = intraday_data_provider.fetch_intraday_ohlcv_batch(
                ["ALPHA", "BETA"],
                interval="15m",
                start="2026-12-08",
                end="2026-12-16",
                batch_size=2,
                cache_ttl_seconds=0,
            )

        self.assertEqual(errors, {})
        self.assertFalse(results["ALPHA"].empty)
        self.assertTrue(results["BETA"].empty)

    def test_supports_hourly_interval(self) -> None:
        raw = make_batch(["ALPHA.NS"])
        with patch.object(intraday_data_provider.yf, "download", return_value=raw) as download:
            results, errors = intraday_data_provider.fetch_intraday_ohlcv_batch(
                ["ALPHA"],
                interval="1h",
                start="2026-12-08",
                end="2026-12-16",
                batch_size=1,
                cache_ttl_seconds=0,
            )

        self.assertEqual(errors, {})
        self.assertFalse(results["ALPHA"].empty)
        self.assertEqual(download.call_args.kwargs["interval"], "1h")

    def test_rejects_unsupported_timeframe(self) -> None:
        with self.assertRaises(ValueError):
            intraday_data_provider.fetch_intraday_ohlcv_batch(
                ["ALPHA"],
                interval="1m",
                start="2026-12-08",
                end="2026-12-16",
            )


if __name__ == "__main__":
    unittest.main()
